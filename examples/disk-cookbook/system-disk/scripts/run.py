#!/usr/bin/env python3
"""Declare the system disk size of a custom AGS sandbox.

1. Create a ``custom`` SandboxTool with ``Resources.Storage=TOOL_DISK``. Every
   sandbox started from this Tool uses that size unless the start request says
   otherwise.
2. Start a sandbox without ``CustomConfiguration``: it inherits the Tool size.
3. Start a sandbox with ``Resources.Storage=INSTANCE_DISK``: the start request
   wins for that sandbox only; the Tool is left unchanged.
4. Print the size each sandbox actually runs with, as reported by the API.

The Tool ID is stored in .state/ so ``make cleanup`` can stop every sandbox of
the Tool and delete it.
"""

from __future__ import annotations

import re
import sys
import time
import uuid

from tencentcloud.common.exception.tencent_cloud_sdk_exception import TencentCloudSDKException

from common import (
    ags_client,
    call,
    clear_state,
    env,
    env_or_unset,
    read_state,
    wait_until,
    write_state,
)

# The example defaults to the public code interpreter image so it runs without
# building an image. Point IMAGE/PORT/PROBE_PATH/COMMAND/ARGS at your own image
# to see the same behaviour there.
DEFAULT_IMAGE = "ccr.ccs.tencentyun.com/ags-image/sandbox-code:latest"
# envd is the in-sandbox agent that the E2B SDK uses for commands and files.
# Exposing it lets you check the disk with, for example, ``df -h /``.
ENVD_PORT = 49983

IMAGE = env("IMAGE", DEFAULT_IMAGE)
# personal (CCR) or enterprise (TCR); the API expects lower case.
IMAGE_REGISTRY_TYPE = env("IMAGE_REGISTRY_TYPE", "personal").lower()
PROBE_PATH = env("PROBE_PATH", "/health")
# A custom Tool requires Command; these are the defaults of the code image.
COMMAND = env("COMMAND", "/init")
# Set ARGS= (empty) in .env to send no Args at all.
ARGS = env_or_unset("ARGS", "sleep,infinity")
CPU = env("CPU", "2")
MEMORY = env("MEMORY", "2Gi")

TOOL_DISK = env("TOOL_DISK", "10Gi")  # declared on the Tool
INSTANCE_DISK = env("INSTANCE_DISK", "20Gi")  # declared on one sandbox start
TIMEOUT = env("INSTANCE_TIMEOUT", "30m")

# Tool states in which the Tool is already going away.
TOOL_GONE = {"DELETING", "DELETED"}


def split_list(value: str) -> list[str]:
    """COMMAND/ARGS are comma separated."""
    return [part for part in (item.strip() for item in value.split(",")) if part]


def port() -> int:
    raw = env("PORT", "49999")
    if not raw.isdigit() or not 1 <= int(raw) <= 65535:
        raise SystemExit(f"PORT={raw!r} is not a port number between 1 and 65535")
    return int(raw)


def supported_disk(gib: int) -> bool:
    """The sizes listed under "Supported sizes and quota" in the README."""
    return 1 <= gib <= 100 or (105 <= gib <= 300 and gib % 5 == 0) or gib in (128, 256)


def check_disk(name: str, value: str) -> None:
    """Reject a malformed size before anything is created.

    The account limit is checked by the API, because it depends on the account
    and the region.
    """
    if not re.fullmatch(r"[1-9][0-9]*Gi", value):
        raise SystemExit(f"{name}={value!r}: use a positive integer with the Gi suffix, e.g. 20Gi")
    if not supported_disk(int(value[:-2])):
        raise SystemExit(
            f"{name}={value} is not a supported size: use 1-100Gi in 1Gi steps, "
            "105-300Gi in 5Gi steps, 128Gi or 256Gi"
        )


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


def check_config() -> None:
    """Fail before creating anything when a setting cannot work."""
    check_disk("TOOL_DISK", TOOL_DISK)
    check_disk("INSTANCE_DISK", INSTANCE_DISK)
    port()
    if not split_list(COMMAND):
        raise SystemExit("COMMAND is required for a custom Tool (comma separated)")
    role_arn()


def resources(storage: str) -> dict[str, str]:
    """The system disk lives in Resources.Storage next to CPU and Memory."""
    return {"CPU": CPU, "Memory": MEMORY, "Storage": storage}


def describe_tool(client, tool_id: str) -> dict:
    resp = call(client, "DescribeSandboxToolList", {"ToolIds": [tool_id]})
    return (resp.get("SandboxToolSet") or [{}])[0]


def storage_of(config: dict | None) -> str:
    """Resources.Storage of a Tool or sandbox configuration."""
    return ((config or {}).get("Resources") or {}).get("Storage", "")


def forget_previous_run(client) -> None:
    """Never lose track of a Tool that an earlier run left in .state/.

    A FAILED Tool cannot run sandboxes, so it is replaced. A Tool that is still
    usable may have running sandboxes; ``make cleanup`` has to remove it first.
    """
    tool_id = read_state("tool_id")
    if not tool_id:
        return
    status = describe_tool(client, tool_id).get("Status", "")
    if status == "FAILED":
        print(f"SandboxTool {tool_id} from the previous run is FAILED; deleting it")
        try:
            call(client, "DeleteSandboxTool", {"ToolId": tool_id})
        except TencentCloudSDKException as exc:
            if not (exc.code or "").startswith("ResourceNotFound"):
                raise
    elif status and status not in TOOL_GONE:
        raise SystemExit(
            f".state/ still tracks SandboxTool {tool_id} ({status}) from a previous run. "
            "Run `make cleanup` first so that Tool and its sandboxes are not left behind."
        )
    clear_state()


def create_tool(client) -> str:
    ports = [{"Name": "http", "Port": port(), "Protocol": "TCP"}]
    if port() != ENVD_PORT:
        ports.append({"Name": "envd", "Port": ENVD_PORT, "Protocol": "TCP"})
    custom_config: dict[str, object] = {
        "Image": IMAGE,
        "ImageRegistryType": IMAGE_REGISTRY_TYPE,
        "Ports": ports,
        "Probe": {
            "HttpGet": {"Path": PROBE_PATH, "Port": port(), "Scheme": "HTTP"},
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


def describe_instance(client, instance_id: str) -> dict:
    resp = call(client, "DescribeSandboxInstanceList", {"InstanceIds": [instance_id]})
    return (resp.get("InstanceSet") or [{}])[0]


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

    wait_until(
        f"sandbox {instance_id}",
        lambda: describe_instance(client, instance_id).get("Status", ""),
        done={"RUNNING"},
        failed={"FAILED", "STOP_FAILED", "STOPPING", "STOPPED"},
        timeout_seconds=600,
        detail=lambda: describe_instance(client, instance_id).get("StopReason", ""),
    )
    configuration = describe_instance(client, instance_id).get("CustomConfiguration")
    return instance_id, storage_of(configuration)


def to_gib(value: str) -> str:
    """DescribeSandboxInstanceList reports the size in MiB, e.g. 20480Mi for 20Gi."""
    if value.endswith("Mi"):
        mib = int(value[:-2])
        return f"{mib / 1024:g}Gi"
    return value


def main() -> int:
    check_config()
    if not read_state("tool_id"):
        clear_state()  # leftovers without a Tool, e.g. the region of an old run
    client = ags_client()
    forget_previous_run(client)

    tool_id = create_tool(client)

    rows = []
    for title, storage in (
        ("inherit the Tool", None),
        (f"override at start ({INSTANCE_DISK})", INSTANCE_DISK),
    ):
        instance_id, reported = start_instance(client, tool_id, storage)
        rows.append((title, instance_id, storage or TOOL_DISK, to_gib(reported)))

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
    tracked_before = read_state("tool_id")
    try:
        result = main()
    except TencentCloudSDKException as exc:
        result = f"{exc.code}: {exc.message} (RequestId={exc.requestId})"
    except SystemExit as exc:
        result = exc.code
    except KeyboardInterrupt:
        result = 130
    if isinstance(result, str):
        print(result, file=sys.stderr)
        result = 1
    if result and read_state("tool_id") not in ("", tracked_before):
        # Whatever failed after the Tool was created, it and any sandbox it
        # started still exist.
        print(
            "The Tool and any sandbox it started are tracked in .state/. "
            "Run `make cleanup` to remove them before running again.",
            file=sys.stderr,
        )
    raise SystemExit(result)
