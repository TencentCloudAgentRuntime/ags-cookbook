#!/usr/bin/env python3
"""Stop the sandboxes and delete the SandboxTool created by run.py."""

from __future__ import annotations

from typing import Any

from tencentcloud.common.exception.tencent_cloud_sdk_exception import TencentCloudSDKException

from common import ags_client, call, read_state, remove_state, wait_until

STOPPED = {"STOPPED", "STOP_FAILED", "FAILED"}


def instances_of(client, tool_id: str) -> list[dict[str, Any]]:
    """Every sandbox that belongs to the Tool, 100 per page."""
    instances: list[dict[str, Any]] = []
    while True:
        resp = call(
            client,
            "DescribeSandboxInstanceList",
            {"ToolId": tool_id, "Offset": len(instances), "Limit": 100},
        )
        page = resp.get("InstanceSet") or []
        instances.extend(page)
        if len(page) < 100:
            return instances


def instance_status(client, instance_id: str) -> str:
    resp = call(client, "DescribeSandboxInstanceList", {"InstanceIds": [instance_id]})
    return (resp.get("InstanceSet") or [{}])[0].get("Status", "")


def stop(client, instance_id: str, status: str) -> None:
    if status in STOPPED:
        print(f"Sandbox {instance_id} is already {status}")
        return
    try:
        call(client, "StopSandboxInstance", {"InstanceId": instance_id})
    except TencentCloudSDKException as exc:
        if not (exc.code or "").startswith("ResourceNotFound"):
            raise
        print(f"Sandbox {instance_id} is already gone")
        return
    wait_until(
        f"sandbox {instance_id}",
        lambda: instance_status(client, instance_id),
        done=STOPPED,
        failed=set(),
        timeout_seconds=300,
    )


def main() -> int:
    tool_id = read_state("tool_id")
    if not tool_id:
        print("Nothing to clean up (.state/ is empty)")
        return 0

    client = ags_client()
    for instance in instances_of(client, tool_id):
        stop(client, instance["InstanceId"], instance.get("Status", ""))

    try:
        call(client, "DeleteSandboxTool", {"ToolId": tool_id})
        print(f"Tool {tool_id} deleted")
    except TencentCloudSDKException as exc:
        if not (exc.code or "").startswith("ResourceNotFound"):
            raise
        print(f"Tool {tool_id} was already deleted")

    for name in ("tool_id", "instance_1", "instance_2", "region"):
        remove_state(name)
    print("CLEANUP_OK")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except TencentCloudSDKException as exc:
        raise SystemExit(f"{exc.code}: {exc.message} (RequestId={exc.requestId})") from None
