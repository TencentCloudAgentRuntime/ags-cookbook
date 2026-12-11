#!/usr/bin/env python3
"""Stop the sandboxes and delete the SandboxTool created by run.py."""

from __future__ import annotations

from typing import Any

from tencentcloud.common.exception.tencent_cloud_sdk_exception import TencentCloudSDKException

from common import ags_client, call, clear_state, read_state, wait_until

STOPPED = {"STOPPED", "STOP_FAILED", "FAILED"}
# Reported when the sandbox no longer shows up in the list at all.
GONE = "GONE"


def not_found(exc: TencentCloudSDKException) -> bool:
    return (exc.code or "").startswith("ResourceNotFound")


def instances_of(client, tool_id: str) -> list[dict[str, Any]]:
    """Every sandbox that belongs to the Tool."""
    instances: list[dict[str, Any]] = []
    while True:
        try:
            resp = call(
                client,
                "DescribeSandboxInstanceList",
                {"ToolId": tool_id, "Offset": len(instances), "Limit": 100},
            )
        except TencentCloudSDKException as exc:
            if not not_found(exc):
                raise
            return instances  # the Tool is gone, and its sandboxes with it
        page = resp.get("InstanceSet") or []
        instances.extend(page)
        if not page or len(instances) >= resp.get("TotalCount", 0):
            return instances


def instance_status(client, instance_id: str) -> str:
    try:
        resp = call(client, "DescribeSandboxInstanceList", {"InstanceIds": [instance_id]})
    except TencentCloudSDKException as exc:
        if not not_found(exc):
            raise
        return GONE
    found = resp.get("InstanceSet") or []
    return found[0].get("Status", "") if found else GONE


def stop(client, instance_id: str, status: str) -> None:
    if status in STOPPED:
        print(f"Sandbox {instance_id} is already {status}")
        return
    if status != "STOPPING":  # already on its way, just wait for it
        try:
            call(client, "StopSandboxInstance", {"InstanceId": instance_id})
        except TencentCloudSDKException as exc:
            if not not_found(exc):
                raise
            print(f"Sandbox {instance_id} is already gone")
            return
    wait_until(
        f"sandbox {instance_id}",
        lambda: instance_status(client, instance_id),
        done=STOPPED | {GONE},
        failed=set(),
        timeout_seconds=300,
    )


def main() -> int:
    tool_id = read_state("tool_id")
    if not tool_id:
        clear_state()  # drop a stray region file so another region is not blocked
        print("Nothing to clean up (.state/ holds no Tool)")
        return 0

    client = ags_client()
    for instance in instances_of(client, tool_id):
        stop(client, instance["InstanceId"], instance.get("Status", ""))

    try:
        call(client, "DeleteSandboxTool", {"ToolId": tool_id})
        print(f"Tool {tool_id} deleted")
    except TencentCloudSDKException as exc:
        if not not_found(exc):
            raise
        print(f"Tool {tool_id} was already deleted")

    clear_state()
    print("CLEANUP_OK")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except TencentCloudSDKException as exc:
        raise SystemExit(f"{exc.code}: {exc.message} (RequestId={exc.requestId})") from None
