# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Tencent.
"""Windows Server desktop sandboxes (WAA tools) on Tencent Cloud AGS.

AGS WAA sandboxes run a Windows Server desktop with the WindowsAgentArena
(WAA) control service on port 5000. That service is not envd: it exposes
synchronous PowerShell/cmd execution (capped at 120 seconds and without
process-tree cleanup), screenshot capture, and single-file upload/download.

This module wraps those endpoints:

* ``AGSWaaClient`` speaks to the control service with the instance token.
* ``run_job`` runs a command through a small PowerShell runner uploaded into
  the sandbox, so commands are not limited to 120 seconds and timeouts or
  cancellation kill the whole process tree.
* Directory transfers are zipped locally/remotely so Unicode and space
  containing paths survive (cmd and tar.exe mangle non-ASCII arguments).
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import shutil
import tempfile
import time
import zipfile
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path
from uuid import uuid4

import httpx
from harbor.environments.base import ExecResult, OutputCallback

WAA_PORT = 5000
TRANSFER_TIMEOUT_SEC = 600
RUNNER_DIR = r"C:\ProgramData\harbor-exec"
RUNNER_PATH = RUNNER_DIR + r"\runner.ps1"

_DEFAULT_REQUEST_TIMEOUT_SEC = 120.0
_KILL_PID_TIMEOUT_SEC = 5.0
_KILL_GRACE_SEC = 10.0
_POLL_START_INTERVAL_SEC = 0.05
_POLL_MAX_INTERVAL_SEC = 1.0
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_INT_RE = re.compile(r"-?[0-9]+")
_WINDOWS_DRIVE_RE = re.compile(r"^[A-Za-z]:[\\/]")

logger = logging.getLogger(__name__)

# The runner receives one JSON spec per job and records the exit code, output,
# error output, and child PID under RUNNER_DIR. It redirects through cmd.exe so
# Harbor's Windows command strings (pipes, redirection, parentheses) behave as
# they do in Docker Windows containers. chcp 65001 makes UTF-8 the console code
# page for the child; PowerShell and most programs then emit UTF-8.
RUNNER_PS1 = r"""param([Parameter(Mandatory=$true)][string]$SpecPath)
$ErrorActionPreference = 'Stop'
$utf8 = New-Object System.Text.UTF8Encoding($false)
try {
  $spec = [System.IO.File]::ReadAllText($SpecPath, [System.Text.Encoding]::UTF8) | ConvertFrom-Json
  if ($spec.cwd) {
    if (-not (Test-Path -LiteralPath $spec.cwd -PathType Container)) {
      [void][System.IO.Directory]::CreateDirectory($spec.cwd)
    }
    Set-Location -LiteralPath $spec.cwd
  }
  if ($spec.env) {
    foreach ($p in $spec.env.PSObject.Properties) {
      [System.Environment]::SetEnvironmentVariable($p.Name, [string]$p.Value, 'Process')
    }
  }
  $psi = New-Object System.Diagnostics.ProcessStartInfo
  $psi.FileName = if ($env:ComSpec) { $env:ComSpec } else { 'cmd.exe' }
  $psi.Arguments = '/d /s /c "chcp 65001 >nul & ' + [string]$spec.command + '"'
  if ($spec.cwd) { $psi.WorkingDirectory = $spec.cwd }
  $psi.UseShellExecute = $false
  $psi.CreateNoWindow = $true
  $psi.RedirectStandardOutput = $true
  $psi.RedirectStandardError = $true
  $psi.StandardOutputEncoding = $utf8
  $psi.StandardErrorEncoding = $utf8
  $p = [System.Diagnostics.Process]::Start($psi)
  [System.IO.File]::WriteAllText([string]$spec.pid, [string]$p.Id, $utf8)
  $outTask = $p.StandardOutput.ReadToEndAsync()
  $errTask = $p.StandardError.ReadToEndAsync()
  $p.WaitForExit()
  [System.IO.File]::WriteAllText([string]$spec.out, $outTask.Result, $utf8)
  [System.IO.File]::WriteAllText([string]$spec.err, $errTask.Result, $utf8)
  [System.IO.File]::WriteAllText([string]$spec.rc, [string]$p.ExitCode, $utf8)
} catch {
  $msg = "runner error: " + $_.Exception.Message
  try { if ($spec.rc) { [System.IO.File]::WriteAllText([string]$spec.rc, "runner-error", $utf8) } } catch {}
  try { if ($spec.err) { [System.IO.File]::WriteAllText([string]$spec.err, $msg, $utf8) } } catch {}
  exit 1
}
"""


class WaaAuthError(RuntimeError):
    """The WAA control service rejected the instance access token."""


class WaaCommandTimeoutError(RuntimeError):
    """The synchronous WAA execute endpoint hit its internal 120s cap."""


def normalize_windows_path(path: str) -> str:
    return str(path).replace("/", "\\")


def windows_parent(path: str) -> str:
    normalized = normalize_windows_path(path).rstrip("\\")
    if "\\" not in normalized:
        return ""
    parent = normalized.rsplit("\\", 1)[0]
    if parent.endswith(":"):
        parent += "\\"
    return parent


def join_windows_path(base: str, path: str) -> str:
    """Resolve *path* against the Windows *base* workdir."""
    value = normalize_windows_path(path)
    if _WINDOWS_DRIVE_RE.match(value) or value.startswith("\\\\"):
        return value
    if not base:
        raise ValueError(
            f"Relative path {path!r} requires a Windows workdir; set "
            "[environment].workdir or start the environment first."
        )
    root = normalize_windows_path(base).rstrip("\\")
    if value.startswith("\\"):
        drive = root[:2] if _WINDOWS_DRIVE_RE.match(root) else ""
        return drive + value
    return f"{root}\\{value.lstrip(chr(92))}"


def ps_quote(value: str) -> str:
    """Quote a literal for a PowerShell single-quoted string."""
    return "'" + value.replace("'", "''") + "'"


def powershell_command(script: str) -> list[str]:
    return [
        "powershell.exe",
        "-NoProfile",
        "-NonInteractive",
        "-ExecutionPolicy",
        "Bypass",
        "-Command",
        script,
    ]


def mkdir_script(path: str) -> str:
    return (
        "[Console]::OutputEncoding=[Text.Encoding]::UTF8; $ErrorActionPreference='Stop'; "
        f"[void][System.IO.Directory]::CreateDirectory({ps_quote(path)})"
    )


def remove_script(paths: Sequence[str]) -> str:
    items = ",".join(ps_quote(path) for path in paths)
    return (
        "[Console]::OutputEncoding=[Text.Encoding]::UTF8; "
        f"Remove-Item -LiteralPath @({items}) -Force -ErrorAction SilentlyContinue"
    )


def create_zip_script(source_dir: str, zip_path: str) -> str:
    return "\n".join(
        [
            "[Console]::OutputEncoding=[Text.Encoding]::UTF8",
            "$ErrorActionPreference='Stop'",
            "Add-Type -AssemblyName System.IO.Compression.FileSystem",
            f"$src={ps_quote(source_dir)}",
            "if (-not (Test-Path -LiteralPath $src -PathType Container)) "
            '{ throw "directory not found: $src" }',
            f"$zip={ps_quote(zip_path)}",
            "if (Test-Path -LiteralPath $zip) { Remove-Item -LiteralPath $zip -Force }",
            "[System.IO.Compression.ZipFile]::CreateFromDirectory($src,$zip,"
            "[System.IO.Compression.CompressionLevel]::Optimal,$false)",
        ]
    )


def extract_zip_script(zip_path: str, target_dir: str) -> str:
    # Extract entry by entry so existing files are overwritten and entries
    # cannot escape the target directory.
    return "\n".join(
        [
            "[Console]::OutputEncoding=[Text.Encoding]::UTF8",
            "$ErrorActionPreference='Stop'",
            "Add-Type -AssemblyName System.IO.Compression.FileSystem",
            f"$zip=[System.IO.Compression.ZipFile]::OpenRead({ps_quote(zip_path)})",
            "try {",
            f"  $root=[System.IO.Path]::GetFullPath({ps_quote(target_dir)})",
            "  [void][System.IO.Directory]::CreateDirectory($root)",
            "  $prefix=$root.TrimEnd('\\') + '\\'",
            "  foreach ($e in $zip.Entries) {",
            "    $rel=$e.FullName.Replace('/','\\')",
            "    $dest=[System.IO.Path]::GetFullPath([System.IO.Path]::Combine($root,$rel))",
            "    if (-not $dest.StartsWith($prefix,[System.StringComparison]::OrdinalIgnoreCase)) "
            '{ throw "zip entry escapes target: $($e.FullName)" }',
            "    if ($rel.EndsWith('\\')) { [void][System.IO.Directory]::CreateDirectory($dest) }",
            "    else { [void][System.IO.Directory]::CreateDirectory("
            "[System.IO.Path]::GetDirectoryName($dest)); "
            "[System.IO.Compression.ZipFileExtensions]::ExtractToFile($e,$dest,$true) }",
            "  }",
            "} finally { $zip.Dispose() }",
        ]
    )


def pack_dir_zip(source_dir: Path | str, archive: Path) -> None:
    """Zip *source_dir* contents (without a root entry) for upload."""
    source = Path(source_dir)
    if not source.is_dir():
        raise NotADirectoryError(f"Not a directory: {source}")
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(source.rglob("*")):
            relative = path.relative_to(source)
            name = relative.as_posix()
            if path.is_symlink():
                raise ValueError(
                    f"Cannot upload symlink {name!r} to an AGS Windows sandbox."
                )
            if path.is_dir():
                if not any(path.iterdir()):
                    zf.writestr(name + "/", b"")
            elif path.is_file():
                zf.write(path, name)


def extract_zip_archive(archive: Path, target_dir: Path | str) -> None:
    """Extract a zip produced on Windows (backslash entry names allowed)."""
    target = Path(target_dir)
    target.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=".harbor-ags-") as temp:
        staging = Path(temp)
        with zipfile.ZipFile(archive) as zf:
            for info in zf.infolist():
                name = info.filename.replace("\\", "/")
                parts = [part for part in name.split("/") if part not in ("", ".")]
                if not parts:
                    continue
                if any(part == ".." for part in parts) or ":" in parts[0]:
                    raise ValueError(
                        f"Refusing to extract unsafe archive entry {info.filename!r}."
                    )
                destination = staging.joinpath(*parts)
                if name.endswith("/"):
                    destination.mkdir(parents=True, exist_ok=True)
                    continue
                destination.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info) as source, destination.open("wb") as output:
                    shutil.copyfileobj(source, output)
        shutil.copytree(staging, target, dirs_exist_ok=True)


def _error_message(response: httpx.Response) -> str:
    try:
        data = response.json()
    except ValueError:
        return response.text.strip()[:300] or f"HTTP {response.status_code}"
    if isinstance(data, dict):
        return str(data.get("message") or data.get("error") or data)[:300]
    return str(data)[:300]


def _snippet(command: str, limit: int = 200) -> str:
    return command if len(command) <= limit else command[:limit] + "..."


class AGSWaaClient:
    """Client for the WAA control service on port 5000 of a Windows sandbox."""

    def __init__(
        self,
        domain: str,
        instance_id: str,
        token: Callable[[], Awaitable[str]],
        request_timeout: float = _DEFAULT_REQUEST_TIMEOUT_SEC,
    ) -> None:
        self._token = token
        self._request_timeout = request_timeout
        self._client = httpx.AsyncClient(
            base_url=f"https://{WAA_PORT}-{instance_id}.{domain}",
            timeout=request_timeout,
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _auth_headers(self) -> dict[str, str]:
        return {"X-Access-Token": await self._token()}

    async def platform(self) -> str:
        response = await self._client.get(
            "/platform",
            headers=await self._auth_headers(),
            timeout=min(max(self._request_timeout, 10.0), 60.0),
        )
        if response.status_code in (401, 403):
            raise WaaAuthError(
                f"WAA control service returned HTTP {response.status_code}"
            )
        if response.status_code != 200:
            raise RuntimeError(
                f"WAA /platform returned HTTP {response.status_code}: "
                f"{_error_message(response)}"
            )
        return response.text.strip()

    async def screenshot(self) -> bytes:
        response = await self._client.get(
            "/screenshot",
            headers=await self._auth_headers(),
            timeout=max(self._request_timeout, 60.0),
        )
        if response.status_code in (401, 403):
            raise WaaAuthError(f"WAA screenshot returned HTTP {response.status_code}")
        if response.status_code != 200:
            raise RuntimeError(
                f"WAA /screenshot returned HTTP {response.status_code}: "
                f"{_error_message(response)}"
            )
        if not response.content.startswith(_PNG_MAGIC):
            raise RuntimeError("WAA /screenshot did not return a PNG image.")
        return response.content

    async def desktop_path(self) -> str:
        response = await self._client.post(
            "/desktop_path",
            json={},
            headers=await self._auth_headers(),
            timeout=min(max(self._request_timeout, 10.0), 60.0),
        )
        if response.status_code != 200:
            raise RuntimeError(
                f"WAA /desktop_path returned HTTP {response.status_code}: "
                f"{_error_message(response)}"
            )
        data = response.json()
        path = data.get("desktop_path") if isinstance(data, dict) else None
        if not path:
            raise RuntimeError("WAA /desktop_path did not return a desktop path.")
        return str(path)

    async def execute(
        self,
        command: str | list[str],
        *,
        shell: bool = False,
        timeout: float = 150.0,
    ) -> dict[str, object]:
        """Call the synchronous /setup/execute endpoint (120s server cap)."""
        response = await self._client.post(
            "/setup/execute",
            json={"command": command, "shell": shell},
            headers=await self._auth_headers(),
            timeout=timeout,
        )
        if response.status_code in (401, 403):
            raise WaaAuthError(f"WAA execute returned HTTP {response.status_code}")
        if response.status_code != 200:
            message = _error_message(response)
            if "timed out" in message.lower():
                raise WaaCommandTimeoutError(f"WAA execute failed: {message}")
            raise RuntimeError(
                f"WAA execute failed (HTTP {response.status_code}): {message}"
            )
        data = response.json()
        if not isinstance(data, dict) or data.get("status") != "success":
            raise RuntimeError(f"WAA execute failed: {data}")
        return data

    async def launch(self, command: str) -> None:
        """Start a detached command with /setup/launch."""
        response = await self._client.post(
            "/setup/launch",
            json={"command": command, "shell": True},
            headers=await self._auth_headers(),
            timeout=max(self._request_timeout, 60.0),
        )
        if response.status_code in (401, 403):
            raise WaaAuthError(f"WAA launch returned HTTP {response.status_code}")
        if response.status_code != 200:
            raise RuntimeError(
                f"WAA launch failed (HTTP {response.status_code}): "
                f"{_error_message(response)}"
            )
        try:
            data = response.json()
        except ValueError:
            return
        if isinstance(data, dict) and data.get("status") == "error":
            raise RuntimeError(f"WAA launch failed: {data.get('message')}")

    async def upload(self, file_path: str, data: bytes) -> None:
        response = await self._client.post(
            "/setup/upload",
            data={"file_path": file_path},
            files={
                "file_data": ("harbor-upload.bin", data, "application/octet-stream")
            },
            headers=await self._auth_headers(),
            timeout=TRANSFER_TIMEOUT_SEC,
        )
        if response.status_code in (401, 403):
            raise WaaAuthError(f"WAA upload returned HTTP {response.status_code}")
        if response.status_code != 200:
            raise RuntimeError(
                f"WAA upload to {file_path!r} failed (HTTP {response.status_code}): "
                f"{_error_message(response)}"
            )

    async def download_optional(self, file_path: str) -> bytes | None:
        response = await self._client.post(
            "/file",
            data={"file_path": file_path},
            headers=await self._auth_headers(),
            timeout=TRANSFER_TIMEOUT_SEC,
        )
        if response.status_code == 404:
            return None
        if response.status_code in (401, 403):
            raise WaaAuthError(f"WAA download returned HTTP {response.status_code}")
        if response.status_code != 200:
            raise RuntimeError(
                f"WAA download of {file_path!r} failed (HTTP {response.status_code}): "
                f"{_error_message(response)}"
            )
        return response.content

    async def download(self, file_path: str) -> bytes:
        data = await self.download_optional(file_path)
        if data is None:
            raise FileNotFoundError(f"AGS Windows file not found: {file_path}")
        return data

    async def remove_files(self, paths: Sequence[str]) -> None:
        if not paths:
            return
        try:
            await self.execute(powershell_command(remove_script(paths)), timeout=60.0)
        except Exception:
            logger.warning("Could not remove AGS Windows files %s", list(paths))

    async def _read_text(self, file_path: str) -> str:
        data = await self.download_optional(file_path)
        if data is None:
            return ""
        return data.decode("utf-8", errors="replace")

    async def _read_rc(self, rc_path: str) -> str | None:
        try:
            data = await self.download_optional(rc_path)
        except httpx.HTTPError:
            return None
        if data is None:
            return None
        text = data.decode("utf-8", errors="replace").strip()
        return text or None

    async def _wait_for_rc(self, rc_path: str, deadline: float | None) -> str | None:
        interval = _POLL_START_INTERVAL_SEC
        while True:
            text = await self._read_rc(rc_path)
            if text is not None:
                return text
            now = time.monotonic()
            if deadline is not None and now >= deadline:
                return None
            sleep_for = interval
            if deadline is not None:
                sleep_for = min(sleep_for, max(0.01, deadline - now))
            await asyncio.sleep(sleep_for)
            interval = min(interval * 1.5, _POLL_MAX_INTERVAL_SEC)

    async def _kill_tree(self, pid_path: str) -> None:
        pid: int | None = None
        deadline = time.monotonic() + _KILL_PID_TIMEOUT_SEC
        while time.monotonic() < deadline:
            try:
                raw = await self.download_optional(pid_path)
            except httpx.HTTPError:
                raw = None
            if raw is not None:
                text = raw.decode("utf-8", errors="replace").strip()
                if text.isdigit():
                    pid = int(text)
                    break
            await asyncio.sleep(0.1)
        if pid is None:
            return
        try:
            await self.execute(f"taskkill /PID {pid} /T /F", shell=True, timeout=60.0)
        except Exception:
            logger.warning("Could not kill AGS Windows process tree %s", pid)

    async def run_ps(
        self, script: str, *, timeout: int | None = TRANSFER_TIMEOUT_SEC
    ) -> ExecResult:
        """Run a PowerShell script through the async runner (no 120s cap)."""
        job = uuid4().hex
        script_path = f"{RUNNER_DIR}\\{job}.ps1"
        # Windows PowerShell 5.1 needs a BOM to read UTF-8 scripts.
        await self.upload(script_path, ("\ufeff" + script).encode("utf-8"))
        try:
            return await self.run_job(
                f'powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "{script_path}"',
                cwd=None,
                env=None,
                timeout=timeout,
                callback=None,
            )
        finally:
            await self.remove_files([script_path])

    async def run_job(
        self,
        command: str,
        *,
        cwd: str | None,
        env: dict[str, str] | None,
        timeout: int | None,
        callback: OutputCallback | None,
    ) -> ExecResult:
        """Run a command via the detached PowerShell runner.

        Unlike /setup/execute, there is no 120 second server cap; on timeout or
        cancellation the whole process tree is terminated with taskkill /T /F.
        """
        job = uuid4().hex
        base = f"{RUNNER_DIR}\\{job}"
        spec: dict[str, object] = {
            "command": command,
            "cwd": cwd or "",
            "env": env or {},
            "out": base + ".out",
            "err": base + ".err",
            "rc": base + ".rc",
            "pid": base + ".pid",
        }
        spec_path = base + ".json"
        cleanup = [spec_path, base + ".out", base + ".err", base + ".rc", base + ".pid"]
        deadline = (
            time.monotonic() + timeout if timeout is not None and timeout > 0 else None
        )
        try:
            await self.upload(
                spec_path, json.dumps(spec, ensure_ascii=False).encode("utf-8")
            )
            await self.launch(
                f"powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass "
                f'-File "{RUNNER_PATH}" -SpecPath "{spec_path}"'
            )
            rc_text = await self._wait_for_rc(str(spec["rc"]), deadline)
            if rc_text is None:
                # The command may have finished right at the deadline.
                rc_text = await self._read_rc(str(spec["rc"]))
            if rc_text is None:
                return await self._timeout_result(command, spec, timeout, callback)
            if rc_text == "runner-error" or not _INT_RE.fullmatch(rc_text):
                detail = await self._read_text(str(spec["err"]))
                raise RuntimeError(
                    f"AGS Windows command runner failed: {detail or rc_text}"
                )
            stdout = await self._read_text(str(spec["out"]))
            stderr = await self._read_text(str(spec["err"]))
            if callback is not None:
                if stdout:
                    await callback(stdout, "stdout")
                if stderr:
                    await callback(stderr, "stderr")
            return ExecResult(stdout=stdout, stderr=stderr, return_code=int(rc_text))
        except asyncio.CancelledError:
            try:
                await self._kill_tree(str(spec["pid"]))
                await self._wait_for_rc(
                    str(spec["rc"]), time.monotonic() + _KILL_GRACE_SEC
                )
            except BaseException:
                logger.warning("Could not stop AGS Windows command after cancellation.")
            raise
        finally:
            try:
                await self.remove_files(cleanup)
            except Exception:
                logger.debug("Could not clean up AGS Windows job files.", exc_info=True)

    async def _timeout_result(
        self,
        command: str,
        spec: dict[str, object],
        timeout: int | None,
        callback: OutputCallback | None,
    ) -> ExecResult:
        await self._kill_tree(str(spec["pid"]))
        await self._wait_for_rc(str(spec["rc"]), time.monotonic() + _KILL_GRACE_SEC)
        stdout = await self._read_text(str(spec["out"]))
        stderr = await self._read_text(str(spec["err"]))
        message = f"AGS Windows command timed out after {timeout}s: {_snippet(command)}"
        if stderr.strip():
            message = f"{stderr.rstrip()}\n{message}"
        if callback is not None:
            if stdout:
                await callback(stdout, "stdout")
            await callback(message + "\n", "stderr")
        return ExecResult(stdout=stdout, stderr=message, return_code=124)
