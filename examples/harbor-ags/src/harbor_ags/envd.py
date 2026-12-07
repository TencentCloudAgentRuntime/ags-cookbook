# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Tencent.
# Adapted from the Harbor AGS integration; moved to an external provider package.
"""Agent Runtime's envd process and file endpoints."""

from __future__ import annotations

import asyncio
import base64
import codecs
import json
import logging
import os
import re
import struct
import tempfile
from collections.abc import AsyncIterator, Awaitable, Callable
from math import ceil
from pathlib import Path
from typing import Any, BinaryIO, cast
from uuid import uuid4

import httpx
from harbor.environments.base import ExecResult, OutputCallback, OutputStream

ENVD_PORT = 49983
TRANSFER_TIMEOUT_SEC = 600
_ENVELOPE = struct.Struct(">BI")
_MAX_FRAME_SIZE = 16 * 1024 * 1024
_FILE_CHUNK_SIZE = 256 * 1024
_SIGNAL_TIMEOUT_SEC = 5
_DEFAULT_KEEPALIVE_SEC = 15
_SERVER_TIMEOUT_GRACE_SEC = 30
_OUTPUT_STREAMS: tuple[OutputStream, ...] = ("stdout", "stderr")
_EXIT_STATUS = re.compile(r"(?:exit status|exited with code) (-?[0-9]+)")
_SIGNAL_STATUS = re.compile(r"(?:signal|terminated by signal) ([0-9]+)")
_NAMED_SIGNAL_STATUS = re.compile(r"signal:\s*(.+?)(?:\s*\(core dumped\))?")
# Go's syscall.Signal.String() descriptions on Linux.
_GO_SIGNAL_NUMBERS: dict[str, int] = {
    "hangup": 1,
    "interrupt": 2,
    "quit": 3,
    "illegal instruction": 4,
    "trace/breakpoint trap": 5,
    "aborted": 6,
    "bus error": 7,
    "floating point exception": 8,
    "killed": 9,
    "user defined signal 1": 10,
    "segmentation fault": 11,
    "user defined signal 2": 12,
    "broken pipe": 13,
    "alarm clock": 14,
    "terminated": 15,
    "stopped": 19,
    "cpu time limit exceeded": 24,
    "file size limit exceeded": 25,
}
logger = logging.getLogger(__name__)


class _ProcessStreamError(RuntimeError):
    """A terminal Connect error reported by envd."""


async def _process_events(response: httpx.Response) -> AsyncIterator[dict[str, Any]]:
    # Connect server streams carry JSON in a 5-byte envelope. HTTP chunks
    # can end at any point in an envelope, including within its header.
    buffer = bytearray()
    async for chunk in response.aiter_bytes():
        buffer.extend(chunk)
        while len(buffer) >= _ENVELOPE.size:
            flags, size = _ENVELOPE.unpack_from(buffer)
            if size > _MAX_FRAME_SIZE:
                raise RuntimeError("AGS envd returned an oversized Connect frame.")
            end = _ENVELOPE.size + size
            if len(buffer) < end:
                break
            payload = bytes(buffer[_ENVELOPE.size : end])
            del buffer[:end]
            if flags == 2:
                if error := (json.loads(payload) if payload else {}).get("error"):
                    code = error.get("code")
                    message = error.get("message")
                    if code == "deadline_exceeded":
                        raise TimeoutError(f"AGS envd command timed out: {message}")
                    raise _ProcessStreamError(
                        f"AGS envd command failed ({code}): {message}"
                    )
                return
            if flags != 0:
                raise RuntimeError(f"Unexpected AGS envd Connect flags: {flags}")
            yield json.loads(payload)["event"]
    raise RuntimeError("AGS envd closed the command stream before its final frame.")


def _process_exit_code(end: dict[str, Any]) -> int:
    code = end.get("exitCode", end.get("exit_code"))
    if code is not None and int(code) >= 0:
        return int(code)

    # Protobuf JSON can omit an explicit zero. When a process is terminated by
    # a signal, Go reports exitCode=-1 with status="signal: <description>".
    status = (end.get("status") or "").strip()
    if match := _EXIT_STATUS.fullmatch(status):
        return int(match[1])
    if match := _SIGNAL_STATUS.fullmatch(status):
        return 128 + int(match[1])
    if match := _NAMED_SIGNAL_STATUS.fullmatch(status):
        if signum := _GO_SIGNAL_NUMBERS.get(match[1].strip().lower()):
            return 128 + signum
    if code is not None:
        return int(code)
    if error := end.get("error"):
        raise RuntimeError(f"AGS envd could not complete the command: {error}")
    if status == "exited" or end.get("exited") is True:
        return 0
    raise RuntimeError("AGS envd did not report a command exit code.")


async def _raise_for_status(response: httpx.Response) -> None:
    try:
        response.raise_for_status()
    except httpx.HTTPStatusError as exc:
        # Surface envd diagnostics without buffering an arbitrary error body.
        detail = bytearray()
        async for chunk in response.aiter_bytes(chunk_size=2048):
            detail.extend(chunk)
            break
        if detail:
            raise httpx.HTTPStatusError(
                f"{exc}\nAGS envd response: {detail.decode('utf-8', errors='replace').strip()}",
                request=exc.request,
                response=exc.response,
            ) from exc
        raise


async def _file_chunks(file: BinaryIO) -> AsyncIterator[bytes]:
    while chunk := await asyncio.to_thread(file.read, _FILE_CHUNK_SIZE):
        yield chunk


def _raw_upload_unsupported(response: httpx.Response) -> bool:
    # The older AGS envd tries the multipart parser and returns HTTP 500.
    # An arbitrary 4xx/5xx can be a failed write or auth error, so only
    # retry a response that specifically rejects the upload format.
    return response.status_code == 415 or (
        response.status_code in (400, 500)
        and "request content-type isn't multipart/form-data" in response.text.lower()
    )


class AGSEnvdClient:
    def __init__(
        self,
        domain: str,
        instance_id: str,
        token: Callable[[], Awaitable[str]],
        request_timeout: float,
    ) -> None:
        self._token = token
        self._request_timeout = request_timeout
        self._use_raw_upload = True
        self._client = httpx.AsyncClient(
            base_url=f"https://{ENVD_PORT}-{instance_id}.{domain}",
            timeout=request_timeout,
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def run(
        self,
        command: str,
        *,
        cwd: str | None,
        user: str | None,
        env: dict[str, str] | None,
        timeout: int | None,
        callback: OutputCallback | None,
    ) -> ExecResult:
        process: dict[str, Any] = {"cmd": "/bin/bash", "args": ["-c", command]}
        if cwd:
            process["cwd"] = cwd
        if env:
            process["envs"] = env
        tag = f"harbor-{uuid4().hex}"
        # Bind /dev/null explicitly; envd defaults stdin to an open pipe when omitted.
        request = json.dumps({"process": process, "tag": tag, "stdin": False}).encode()
        keepalive_sec = max(
            1, min(_DEFAULT_KEEPALIVE_SEC, int(self._request_timeout // 2))
        )
        headers = {
            "X-Access-Token": await self._token(),
            "Content-Type": "application/connect+json",
            "Connect-Protocol-Version": "1",
            "Connect-Content-Encoding": "identity",
            "Connect-Accept-Encoding": "identity",
            "Keepalive-Ping-Interval": str(keepalive_sec),
        }
        deadline = timeout if timeout is not None and timeout > 0 else None
        if deadline is not None:
            # Give the server a grace margin so client timeout reliably raises
            # TimeoutError and sends SIGKILL rather than racing with envd's
            # own context cancellation, while still capping orphaned commands.
            headers["Connect-Timeout-Ms"] = str(
                ceil((deadline + _SERVER_TIMEOUT_GRACE_SEC) * 1000)
            )

        output: dict[OutputStream, list[str]] = {
            stream: [] for stream in _OUTPUT_STREAMS
        }
        decoders = {
            stream: codecs.getincrementaldecoder("utf-8")(errors="replace")
            for stream in _OUTPUT_STREAMS
        }
        return_code = None
        process_started = False
        process_pid: int | None = None
        process_ended = False
        stream_rejected = False
        try:
            async with (
                asyncio.timeout(deadline),
                self._client.stream(
                    "POST",
                    "/process.Process/Start",
                    content=_ENVELOPE.pack(0, len(request)) + request,
                    headers=headers,
                    auth=httpx.BasicAuth(user, "")
                    if user is not None
                    else httpx.Auth(),
                ) as response,
            ):
                stream_rejected = not response.is_success
                await _raise_for_status(response)
                async for event in _process_events(response):
                    if (start_event := event.get("start")) is not None:
                        process_started = True
                        raw_pid = (
                            start_event.get("pid")
                            if isinstance(start_event, dict)
                            else None
                        )
                        if isinstance(raw_pid, int) and not isinstance(raw_pid, bool):
                            process_pid = raw_pid
                        elif isinstance(raw_pid, str) and raw_pid.isdigit():
                            process_pid = int(raw_pid)
                    if data := event.get("data"):
                        for stream in _OUTPUT_STREAMS:
                            if encoded := data.get(stream):
                                chunk = decoders[stream].decode(
                                    base64.b64decode(encoded)
                                )
                                output[stream].append(chunk)
                                if callback and chunk:
                                    await callback(chunk, stream)
                    if (end := event.get("end")) is not None:
                        process_ended = True
                        return_code = _process_exit_code(end)

            if return_code is None:
                raise RuntimeError("AGS envd did not report a command exit code.")
        except (Exception, asyncio.CancelledError) as exc:
            rejected_start = (
                isinstance(exc, _ProcessStreamError) and not process_started
            )
            if not (process_ended or stream_rejected or rejected_start):
                await self._abort_process(tag, user, pid=process_pid)
            raise

        for stream in _OUTPUT_STREAMS:
            chunk = decoders[stream].decode(b"", final=True)
            output[stream].append(chunk)
            if callback and chunk:
                await callback(chunk, stream)
        return ExecResult(
            stdout="".join(output["stdout"]),
            stderr="".join(output["stderr"]),
            return_code=return_code,
        )

    async def _abort_process(
        self, tag: str, user: str | None, *, pid: int | None = None
    ) -> None:
        # Prefer PID lookup when StartEvent arrived: envd 0.5.14-oci's tag
        # selector stops iterating its process map on the first mismatch. Fall
        # back to the unique tag when StartEvent never reached us.
        selector: dict[str, Any] = {"pid": pid} if pid is not None else {"tag": tag}
        try:
            async with asyncio.timeout(_SIGNAL_TIMEOUT_SEC):
                response = await self._client.post(
                    "/process.Process/SendSignal",
                    json={"process": selector, "signal": "SIGNAL_SIGKILL"},
                    headers={
                        "X-Access-Token": await self._token(),
                        "Connect-Protocol-Version": "1",
                    },
                    auth=httpx.BasicAuth(user, "")
                    if user is not None
                    else httpx.Auth(),
                )
                if response.status_code != 404:
                    await _raise_for_status(response)
        except Exception:
            logger.warning(
                "Could not stop AGS envd process %s.",
                pid if pid is not None else tag,
                exc_info=True,
            )

    async def upload_file(self, source: Path, target: str) -> None:
        headers = {"X-Access-Token": await self._token()}
        params = {"path": target, "username": "root"}
        with await asyncio.to_thread(source.open, "rb") as opened:
            file = cast(BinaryIO, opened)
            if self._use_raw_upload:
                size = os.fstat(file.fileno()).st_size
                response = await self._client.post(
                    "/files",
                    params=params,
                    content=_file_chunks(file),
                    headers={
                        **headers,
                        "Content-Type": "application/octet-stream",
                        "Content-Length": str(size),
                    },
                    timeout=TRANSFER_TIMEOUT_SEC,
                )
                if not _raw_upload_unsupported(response):
                    await _raise_for_status(response)
                    return
                self._use_raw_upload = False
                await asyncio.to_thread(file.seek, 0)

            response = await self._client.post(
                "/files",
                params=params,
                files={"file": (target, file)},
                headers=headers,
                timeout=TRANSFER_TIMEOUT_SEC,
            )
            await _raise_for_status(response)

    async def download_file(self, source: str, target: Path) -> None:
        target.parent.mkdir(parents=True, exist_ok=True)
        async with self._client.stream(
            "GET",
            "/files",
            params={"path": source, "username": "root"},
            headers={"X-Access-Token": await self._token()},
            timeout=TRANSFER_TIMEOUT_SEC,
        ) as response:
            await _raise_for_status(response)
            with tempfile.TemporaryDirectory(dir=target.parent) as temp:
                partial = Path(temp) / "download"
                with partial.open("wb") as output:
                    async for chunk in response.aiter_bytes(
                        chunk_size=_FILE_CHUNK_SIZE
                    ):
                        await asyncio.to_thread(output.write, chunk)
                partial.replace(target)
