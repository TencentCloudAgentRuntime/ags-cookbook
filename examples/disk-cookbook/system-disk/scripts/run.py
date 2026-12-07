#!/usr/bin/env python3
"""Declare the system disk size of a custom AGS sandbox.

1. Create a ``custom`` SandboxTool with ``Resources.Storage=TOOL_DISK``. Every
   sandbox started from this Tool uses that size unless the start request says
   otherwise.
2. Start a sandbox without ``CustomConfiguration``: it inherits the Tool size.
3. Start a sandbox with ``Resources.Storage=INSTANCE_DISK``: the start request
   wins for that sandbox only; the Tool is left unchanged.
4. Print the size each sandbox actually runs with, as reported by the API.

The Tool and the two sandbox IDs are stored in .state/ so ``make cleanup`` can
delete them.
"""

from __future__ import annotations

import time
import uuid

from tencentcloud.common.exception.tencent_cloud_sdk_exception import TencentCloudSDKException

from common import ags_client, call, env, wait_until, write_state

# The example defaults to the public code interpreter image so it runs without
# building an image. Point IMAGE/PORT/PROBE_PATH/COMMAND/ARGS at your own image
# to see the same behaviour there.
DEFAULT_IMAGE = "ccr.ccs.tencentyun.com/ags-image/sandbox-code:latest"

IMAGE = env("IMAGE", DEFAULT_IMAGE)
IMAGE_REGISTRY_TYPE = env("IMAGE_REGISTRY_TYPE", "personal")  # personal (CCR) or enterprise (TCR)
PORT = int(env("PORT", "49999"))
PROBE_PATH = env("PROBE_PATH", "/health")
# A custom Tool requires Command; these are the defaults of the code image.
COMMAND = env("COMMAND", "/init")
ARGS = env("ARGS", "sleep,infinity")
CPU = env("CPU", "2")
MEMORY = env("MEMORY", "2Gi")

TOOL_DISK = env("TOOL_DISK", "50Gi")  # declared on the Tool
INSTANCE_DISK = env("INSTANCE_DISK", "128Gi")  # declared on one sandbox start
TIMEOUT = env("INSTANCE_TIMEOUT", "30m")


def split_list(value: str) -> list[str]:
    """COMMAND/ARGS are comma separated."""
    return [part for part in (item.strip() for item in value.split(",")) if part]


def role_arn() -> str:
    """AGS assumes this role to pull the image.

    It is required whenever ImageRegistryType is personal or enterprise, which
    includes the default code interpreter image.
    """
    value = env("ROLE_ARN")
    if value and "<" not in value and not value.startswith("your_"):
        return value
    if IMAGE_REGISTRY_TYPE in ("personal", "enterprise"):
        raise SystemExit(
            f"ROLE_ARN is required for ImageRegistryType={IMAGE_REGISTRY_TYPE}. "
            "Create a role that lets AGS pull the image and set ROLE_ARN (see .env.example)."
        )
    return ""


def resources(storage: str) -> dict[str, str]:
    """The system disk lives in Resources.Storage next to CPU and Memory."""
    return {"CPU": CPU, "Memory": MEMORY, "Storage": storage}


def describe_tool(client, tool_id: str) -> dict:
    resp = call(client, "DescribeSandboxToolList", {"ToolIds": [tool_id]})
    return (resp.get("SandboxToolSet") or [{}])[0]


def storage_of(config: dict | None) -> str:
    """Resources.Storage of a Tool or sandbox configuration."""
    return ((config or {}).get("Resources") or {}).get("Storage", "")


def create_tool(client) -> str:
    custom_config: dict[str, object] = {
        "Image": IMAGE,
        "ImageRegistryType": IMAGE_REGISTRY_TYPE,
        "Ports": [{"Name": "http", "Port": PORT, "Protocol": "TCP"}],
        "Probe": {
            "HttpGet": {"Path": PROBE_PATH, "Port": PORT, "Scheme": "HTTP"},
            "ReadyTimeoutMs": 30000,
            "ProbeTimeoutMs": 1000,
            "ProbePeriodMs": 1000,
            "SuccessThreshold": 1,
            "FailureThreshold": 30,
        },
        # The size declared here is the default for every sandbox of this Tool.
        "Resources": resources(TOOL_DISK),
    }
    # Command is required for a custom Tool; Args is optional.
    custom_config["Command"] = split_list(COMMAND)
    args = split_list(ARGS)
    if args:
        custom_config["Args"] = args

    name = f"system-disk-{time.strftime('%m%d%H%M%S')}"
    params: dict[str, object] = {
        "ToolName": name,
        "ToolType": "custom",  # Resources.Storage applies to custom Tools
        "Description": "custom sandbox with a declared system disk size",
        "DefaultTimeout": "30m",
        "NetworkConfiguration": {"NetworkMode": "PUBLIC"},
        "CustomConfiguration": custom_config,
        "ClientToken": str(uuid.uuid4()),
    }
    role = role_arn()
    if role:
        params["RoleArn"] = role

    tool_id = call(client, "CreateSandboxTool", params)["ToolId"]
    print(f"Created SandboxTool {name}: {tool_id}")
    write_state("tool_id", tool_id)

    wait_until(
        "tool",
        lambda: describe_tool(client, tool_id).get("Status", ""),
        done={"ACTIVE"},
        failed={"FAILED", "DELETING", "DELETED"},
        timeout_seconds=900,
        detail=lambda: describe_tool(client, tool_id).get("StatusReason", ""),
    )
    tool = describe_tool(client, tool_id)
    print(f"Tool reports Resources.Storage = {storage_of(tool.get('CustomConfiguration'))}")
    return tool_id


def instance_storage(client, instance_id: str) -> str:
    resp = call(client, "DescribeSandboxInstanceList", {"InstanceIds": [instance_id]})
    instance = (resp.get("InstanceSet") or [{}])[0]
    return storage_of(instance.get("CustomConfiguration"))


def start_instance(client, tool_id: str, storage: str | None) -> tuple[str, str]:
    """Start one sandbox, optionally overriding the Tool's system disk size.

    ``storage=None`` keeps the Tool configuration. When it is set, CPU and
    Memory must be sent as well: the start request replaces the whole
    Resources block instead of patching one field.
    """
    params: dict[str, object] = {
        "ToolId": tool_id,
        "Timeout": TIMEOUT,
        "ClientToken": str(uuid.uuid4()),
    }
    if storage:
        params["CustomConfiguration"] = {"Resources": resources(storage)}

    instance_id = call(client, "StartSandboxInstance", params)["Instance"]["InstanceId"]
    print(f"Started sandbox {instance_id}")

    def status() -> str:
        resp = call(client, "DescribeSandboxInstanceList", {"InstanceIds": [instance_id]})
        return (resp.get("InstanceSet") or [{}])[0].get("Status", "")

    wait_until(
        f"sandbox {instance_id}",
        status,
        done={"RUNNING"},
        failed={"FAILED", "STOP_FAILED", "STOPPING", "STOPPED"},
        timeout_seconds=600,
    )
    return instance_id, instance_storage(client, instance_id)


def to_gib(value: str) -> str:
    """The API reports the effective size in MiB, for example 51200Mi for 50Gi."""
    if value.endswith("Mi"):
        mib = int(value[:-2])
        return f"{mib / 1024:g}Gi"
    return value


def main() -> int:
    client = ags_client()

    tool_id = create_tool(client)

    rows = []
    for title, storage in (
        ("inherit the Tool", None),
        (f"override at start ({INSTANCE_DISK})", INSTANCE_DISK),
    ):
        instance_id, reported = start_instance(client, tool_id, storage)
        rows.append((title, instance_id, storage or TOOL_DISK, to_gib(reported)))
        write_state(f"instance_{len(rows)}", instance_id)

    # Sandbox IDs are long, so size the columns from the data instead of guessing.
    table = [("scenario", "sandbox", "declared", "effective"), *rows]
    widths = [max(len(str(row[i])) for row in table) + 2 for i in range(len(table[0]))]
    print()
    for row in table:
        line = "".join(str(cell).ljust(width) for cell, width in zip(row, widths, strict=True))
        print(line.rstrip())

    # The override applies to that sandbox only: the Tool must be unchanged.
    tool_declared = storage_of(describe_tool(client, tool_id).get("CustomConfiguration"))
    if tool_declared != TOOL_DISK:
        print(f"ERROR: the Tool now declares {tool_declared}, expected {TOOL_DISK}")
        return 1

    wrong = [row for row in rows if row[2] != row[3]]
    if wrong:
        for title, instance_id, declared, effective in wrong:
            print(f"ERROR: {instance_id} ({title}) declared {declared} but reports {effective}")
        return 1

    print(
        "\nBoth sandboxes run with the declared sizes. The Tool still declares "
        f"{TOOL_DISK}; the {INSTANCE_DISK} sandbox does not change it."
    )
    print("Run `make cleanup` to stop the sandboxes and delete the Tool.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except TencentCloudSDKException as exc:
        raise SystemExit(f"{exc.code}: {exc.message} (RequestId={exc.requestId})") from None
