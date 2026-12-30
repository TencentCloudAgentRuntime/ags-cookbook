# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Tencent.
"""Tests for the AGS Windows (WAA) sandbox path.

A small in-memory fake of the WAA control service (port 5000) backs the
AGSWaaClient tests and the environment start/exec/transfer tests, so no cloud
credentials or network access are required.
"""

from __future__ import annotations

import asyncio
import email
import io
import json
import logging
import re
import time
import zipfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.parse import parse_qs

import httpx
import pytest
from harbor.environments.base import ExecResult
from harbor.environments.factory import EnvironmentFactory
from harbor.models.task.config import (
    EnvironmentConfig,
    NetworkMode,
    NetworkPolicy,
)
from harbor.models.trial.config import ResourceMode
from harbor.models.trial.paths import TrialPaths
from tencentcloud.ags.v20250920 import models
from tencentcloud.common.exception.tencent_cloud_sdk_exception import (
    TencentCloudSDKException,
)

from harbor_ags.environment import AGSEnvironment, AGSOptions
from harbor_ags.windows import (
    RUNNER_DIR,
    RUNNER_PATH,
    AGSWaaClient,
    WaaAuthError,
    WaaCommandTimeoutError,
    extract_zip_archive,
    join_windows_path,
    pack_dir_zip,
)

PNG = b"\x89PNG\r\n\x1a\n" + b"fake-png"


def _ps_literal(script: str, pattern: str) -> str:
    match = re.search(pattern, script)
    assert match, f"pattern {pattern!r} not found in script:\n{script}"
    raw = match.group(1)
    assert raw.startswith("'") and raw.endswith("'")
    return raw[1:-1].replace("''", "'")


def _parse_multipart(request: httpx.Request) -> tuple[dict[str, str], dict[str, bytes]]:
    content_type = request.headers["content-type"]
    raw = (
        b"Content-Type: "
        + content_type.encode("latin-1")
        + b"\r\nMIME-Version: 1.0\r\n\r\n"
        + request.content
    )
    message = email.message_from_bytes(raw)
    fields: dict[str, str] = {}
    files: dict[str, bytes] = {}
    for part in message.walk():
        if part.is_multipart():
            continue
        name = part.get_param("name", header="content-disposition")
        payload = part.get_payload(decode=True) or b""
        if part.get_filename() is not None:
            files[str(name)] = payload
        else:
            fields[str(name)] = payload.decode("utf-8")
    return fields, files


class FakeWaaServer:
    """In-memory WAA control service used through httpx.MockTransport."""

    def __init__(self, token: str = "tok") -> None:
        self.token = token
        self.files: dict[str, bytes] = {}
        self.dirs: set[str] = set()
        self.platform_name = "Windows"
        self.platform_failures = 0
        self.platform_status = 502
        self.screenshot_bytes = PNG
        self.interactive = "True"
        self.session = "1"
        self.desktop = r"C:\Users\Docker\Desktop"
        self.killed: list[str] = []
        self.specs: list[dict[str, Any]] = []
        self.ps_scripts: list[str] = []
        self.pending: dict[str, dict[str, Any]] = {}
        self.behavior: Any = lambda spec: {"rc": "0", "out": "", "err": ""}
        self.token_rejected = False

    # ----- fake filesystem helpers -----
    def _complete(self, spec: dict[str, Any], rc: str, out: str, err: str) -> None:
        self.files[spec["out"]] = out.encode("utf-8")
        self.files[spec["err"]] = err.encode("utf-8")
        self.files[spec["rc"]] = rc.encode("utf-8")

    def _zip_directory(self, source: str, zip_path: str) -> None:
        prefix = source.rstrip("\\").lower() + "\\"
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
            for path, data in sorted(self.files.items()):
                if path.lower().startswith(prefix):
                    zf.writestr(path[len(prefix) :].replace("/", "\\"), data)
            for directory in sorted(self.dirs):
                lowered = directory.lower()
                if lowered.startswith(prefix):
                    relative = directory[len(prefix) :]
                    if relative and not any(
                        p.lower().startswith(lowered + "\\") for p in self.files
                    ):
                        zf.writestr(relative + "\\", b"")
        self.files[zip_path] = buffer.getvalue()

    def _extract_zip(self, zip_path: str, root: str) -> None:
        root = root.rstrip("\\")
        with zipfile.ZipFile(io.BytesIO(self.files[zip_path])) as zf:
            for info in zf.infolist():
                name = info.filename.replace("/", "\\")
                if name.endswith("\\"):
                    self.dirs.add(root + "\\" + name.rstrip("\\"))
                    continue
                destination = root + "\\" + name
                parent = destination.rsplit("\\", 1)[0]
                self.dirs.add(parent)
                self.files[destination] = zf.read(info)

    def _run_ps_script(self, script: str) -> tuple[str, str, str]:
        if "CreateFromDirectory" in script:
            source = _ps_literal(script, r"\$src=('(?:[^']|'')*')")
            zip_path = _ps_literal(script, r"\$zip=('(?:[^']|'')*')")
            self._zip_directory(source, zip_path)
        elif "OpenRead" in script:
            zip_path = _ps_literal(script, r"OpenRead\(('(?:[^']|'')*')\)")
            root = _ps_literal(script, r"GetFullPath\(('(?:[^']|'')*')\)")
            self._extract_zip(zip_path, root)
        else:
            raise AssertionError(f"unexpected PowerShell script:\n{script}")
        return "0", "", ""

    def _run_spec(self, spec: dict[str, Any]) -> None:
        self.specs.append(spec)
        command = str(spec["command"])
        if "if not exist" in command and "mkdir " in command:
            for quoted, bare in re.findall(r'mkdir (?:"([^"]+)"|([^\s&]+))', command):
                self.dirs.add(quoted or bare)
            self._complete(spec, "0", "", "")
            return
        match = re.search(r'-File "([^"]+)"', command)
        if match and match.group(1).lower() != RUNNER_PATH.lower():
            script = self.files.get(match.group(1), b"").decode("utf-8-sig")
            self.ps_scripts.append(script)
            self._complete(spec, *self._run_ps_script(script))
            return
        behavior = self.behavior(spec)
        pid = behavior.get("pid", "4242")
        if pid:
            self.files[str(spec["pid"])] = str(pid).encode("utf-8")
        if behavior.get("hang"):
            self.pending[str(spec["rc"])] = spec
            return
        self._complete(
            spec,
            str(behavior.get("rc", "0")),
            str(behavior.get("out", "")),
            str(behavior.get("err", "")),
        )

    def _finish_pending(self, pid: str) -> None:
        for key, spec in list(self.pending.items()):
            if self.files.get(str(spec["pid"]), b"").decode() == pid:
                del self.pending[key]
                self._complete(spec, "1", "partial out\n", "")

    # ----- HTTP handling -----
    def handle(self, request: httpx.Request) -> httpx.Response:
        if self.token_rejected or request.headers.get("X-Access-Token") != self.token:
            return httpx.Response(401, json={"message": "unauthorized"})
        path = request.url.path
        if path == "/platform":
            if self.platform_failures:
                self.platform_failures -= 1
                return httpx.Response(self.platform_status, text="UPSTREAM_DIAL_ERROR")
            return httpx.Response(200, text=self.platform_name)
        if path == "/screenshot":
            return httpx.Response(
                200,
                content=self.screenshot_bytes,
                headers={"content-type": "image/png"},
            )
        if path == "/desktop_path":
            return httpx.Response(200, json={"desktop_path": self.desktop})
        if path == "/setup/upload":
            fields, files = _parse_multipart(request)
            file_path = fields["file_path"]
            self.files[file_path] = files["file_data"]
            parent = file_path.rsplit("\\", 1)[0]
            self.dirs.add(parent)
            return httpx.Response(200, text="File Uploaded")
        if path == "/file":
            form = parse_qs(request.content.decode("utf-8"))
            file_path = form["file_path"][0]
            data = self.files.get(file_path)
            if data is None:
                return httpx.Response(404, json={"error": "File not found"})
            return httpx.Response(200, content=data)
        if path == "/setup/launch":
            command = json.loads(request.content)["command"]
            match = re.search(r'-SpecPath "([^"]+)"', command)
            assert match, command
            spec = json.loads(self.files[match.group(1)].decode("utf-8"))
            self._run_spec(spec)
            return httpx.Response(
                200,
                json={
                    "activated": True,
                    "matched": True,
                    "title": "",
                    "status": "success",
                },
            )
        if path == "/setup/execute":
            body = json.loads(request.content)
            command = body["command"]
            if isinstance(command, list):
                script = command[-1]
                if "CreateDirectory(" in script:
                    directory = _ps_literal(
                        script, r"CreateDirectory\(('(?:[^']|'')*')\)"
                    )
                    self.dirs.add(directory)
                    return httpx.Response(
                        200,
                        json={
                            "status": "success",
                            "output": "",
                            "error": "",
                            "returncode": 0,
                        },
                    )
                if "Remove-Item -LiteralPath @(" in script:
                    items = script.split("Remove-Item -LiteralPath @(", 1)[1].split(
                        ")", 1
                    )[0]
                    for quoted in re.findall(r"'(?:[^']|'')*'", items):
                        target = quoted[1:-1].replace("''", "'")
                        self.files.pop(target, None)
                        self.dirs.discard(target)
                    return httpx.Response(
                        200,
                        json={
                            "status": "success",
                            "output": "",
                            "error": "",
                            "returncode": 0,
                        },
                    )
                if "Win32_OperatingSystem" in script:
                    output = "\n".join(
                        [
                            "os=Microsoft Windows Server 2025 Datacenter",
                            "version=10.0.26100",
                            "user=Docker",
                            f"session={self.session}",
                            f"interactive={self.interactive}",
                        ]
                    )
                    return httpx.Response(
                        200,
                        json={
                            "status": "success",
                            "output": output,
                            "error": "",
                            "returncode": 0,
                        },
                    )
                raise AssertionError(f"unexpected execute script: {script}")
            assert isinstance(command, str)
            if command.startswith("taskkill /PID "):
                pid = command.split()[2]
                self.killed.append(pid)
                self._finish_pending(pid)
                return httpx.Response(
                    200,
                    json={
                        "status": "success",
                        "output": "SUCCESS: terminated",
                        "error": "",
                        "returncode": 0,
                    },
                )
            return httpx.Response(
                200,
                json={"status": "success", "output": "", "error": "", "returncode": 0},
            )
        raise AssertionError(f"unexpected WAA request: {request.method} {path}")


# ---------------------------------------------------------------------------
# Client-level tests
# ---------------------------------------------------------------------------


def _make_client(server: FakeWaaServer) -> AGSWaaClient:
    client = AGSWaaClient(
        "ap-guangzhou.tencentags.com",
        "test",
        lambda: _resolved(server.token),
        30,
    )
    client._client = httpx.AsyncClient(
        base_url="https://5000-test.ap-guangzhou.tencentags.com",
        transport=httpx.MockTransport(server.handle),
    )
    return client


async def _resolved(value: str) -> str:
    return value


async def test_waa_client_platform_screenshot_and_auth():
    server = FakeWaaServer()
    client = _make_client(server)
    try:
        assert await client.platform() == "Windows"
        assert await client.screenshot() == PNG
        assert await client.desktop_path() == r"C:\Users\Docker\Desktop"
        server.token_rejected = True
        with pytest.raises(WaaAuthError):
            await client.platform()
        with pytest.raises(WaaAuthError):
            await client.screenshot()
        with pytest.raises(WaaAuthError):
            await client.upload("C:\\x.bin", b"x")
        with pytest.raises(WaaAuthError):
            await client.download("C:\\x.bin")
    finally:
        await client.aclose()


async def test_waa_client_upload_download_and_missing_file():
    server = FakeWaaServer()
    client = _make_client(server)
    try:
        name = r"C:\Users\Docker\Desktop\中文 目录\测试 文件.bin"
        data = bytes(range(256)) * 100
        await client.upload(name, data)
        assert server.files[name] == data
        assert await client.download(name) == data
        assert await client.download_optional(r"C:\missing.txt") is None
        with pytest.raises(FileNotFoundError, match="missing"):
            await client.download(r"C:\missing.txt")
    finally:
        await client.aclose()


async def test_waa_client_execute_error_mapping():
    def handle(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if "slow" in str(body["command"]):
            return httpx.Response(
                500,
                json={
                    "status": "error",
                    "message": "Command 'slow' timed out after 120 seconds",
                },
            )
        if "boom" in str(body["command"]):
            return httpx.Response(500, json={"status": "error", "message": "boom"})
        return httpx.Response(
            200,
            json={"status": "success", "output": "ok", "error": "", "returncode": 0},
        )

    client = AGSWaaClient(
        "ap-guangzhou.tencentags.com", "test", lambda: _resolved("tok"), 30
    )
    client._client = httpx.AsyncClient(
        base_url="https://5000-test.ap-guangzhou.tencentags.com",
        transport=httpx.MockTransport(handle),
    )
    try:
        assert (await client.execute(["powershell.exe", "-Command", "ok"]))[
            "output"
        ] == "ok"
        with pytest.raises(WaaCommandTimeoutError, match="timed out after 120"):
            await client.execute("slow", shell=True)
        with pytest.raises(RuntimeError, match="boom"):
            await client.execute("boom", shell=True)
    finally:
        await client.aclose()


async def test_waa_client_launch_reports_server_error():
    client = AGSWaaClient(
        "ap-guangzhou.tencentags.com", "test", lambda: _resolved("tok"), 30
    )
    client._client = httpx.AsyncClient(
        base_url="https://5000-test.ap-guangzhou.tencentags.com",
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                500, json={"status": "error", "message": "launch exploded"}
            )
        ),
    )
    try:
        with pytest.raises(RuntimeError, match="launch exploded"):
            await client.launch("notepad.exe")
    finally:
        await client.aclose()


# ---------------------------------------------------------------------------
# Path and archive helpers
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("base", "path", "expected"),
    [
        (r"C:\app", r"C:/logs/agent", r"C:\logs\agent"),
        (r"C:\app", "sub/file.txt", r"C:\app\sub\file.txt"),
        (r"C:\app", r"\rooted.txt", r"C:\rooted.txt"),
        (r"C:\app", r"\\server\share\x", r"\\server\share\x"),
        (r"C:\app\\", r"sub\a.txt", r"C:\app\sub\a.txt"),
    ],
)
def test_join_windows_path(base, path, expected):
    assert join_windows_path(base, path) == expected


def test_join_windows_path_relative_without_base_raises():
    with pytest.raises(ValueError, match="workdir"):
        join_windows_path("", "relative.txt")


def test_extract_zip_archive_handles_backslashes_and_unicode(tmp_path):
    archive = tmp_path / "win.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("中文 目录\\文件 1.txt", b"hello")
        zf.writestr("plain/ascii.txt", b"ascii")
        zf.writestr("空 目录\\", b"")
    target = tmp_path / "out"
    target.mkdir()
    (target / "existing.txt").write_text("keep")
    extract_zip_archive(archive, target)
    assert (target / "中文 目录" / "文件 1.txt").read_bytes() == b"hello"
    assert (target / "plain" / "ascii.txt").read_bytes() == b"ascii"
    assert (target / "空 目录").is_dir()
    assert (target / "existing.txt").read_text() == "keep"


@pytest.mark.parametrize(
    "name", ["..\\escape.txt", "a/../../escape.txt", "C:\\evil.txt"]
)
def test_extract_zip_archive_rejects_path_traversal(tmp_path, name):
    archive = tmp_path / "evil.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr(name, b"evil")
    with pytest.raises(ValueError, match="unsafe"):
        extract_zip_archive(archive, tmp_path / "out")
    assert not (tmp_path / "escape.txt").exists()


def test_pack_dir_zip_omits_root_and_keeps_empty_dirs(tmp_path):
    source = tmp_path / "src"
    (source / "中文 目录").mkdir(parents=True)
    (source / "中文 目录" / "a.txt").write_bytes(b"a")
    (source / "空 目录").mkdir()
    archive = tmp_path / "out.zip"
    pack_dir_zip(source, archive)
    with zipfile.ZipFile(archive) as zf:
        names = sorted(zf.namelist())
    assert names == ["中文 目录/a.txt", "空 目录/"]


def test_pack_dir_zip_rejects_symlinks(tmp_path):
    source = tmp_path / "src"
    source.mkdir()
    (source / "real.txt").write_text("x")
    link = source / "link.txt"
    try:
        link.symlink_to(source / "real.txt")
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are not available on this platform")
    with pytest.raises(ValueError, match="symlink"):
        pack_dir_zip(source, tmp_path / "out.zip")


# ---------------------------------------------------------------------------
# Environment option / validation tests
# ---------------------------------------------------------------------------


def _set_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    for key, value in {
        "TENCENTCLOUD_SECRET_ID": "test-id",
        "TENCENTCLOUD_SECRET_KEY": "test-key",
        "AGS_REGION": "ap-guangzhou",
    }.items():
        monkeypatch.setenv(key, value)
    for key in ("AGS_TOOL", "AGS_WINDOWS_TOOL", "AGS_REGISTRY_REPOSITORY"):
        monkeypatch.delenv(key, raising=False)


def _windows_config(**kwargs: Any) -> EnvironmentConfig:
    kwargs.setdefault("workdir", r"C:\app")
    return EnvironmentConfig(os="windows", **kwargs)


def _create_environment(
    tmp_path: Path,
    *,
    task_env: EnvironmentConfig | None = None,
    environment_dir: Path | None = None,
    **kwargs: Any,
) -> AGSEnvironment:
    return EnvironmentFactory.create_environment_from_import_path(
        "harbor_ags.environment:AGSEnvironment",
        environment_dir=environment_dir or tmp_path / "environment",
        environment_name="test",
        session_id="test__windows",
        trial_paths=TrialPaths(trial_dir=tmp_path),
        task_env_config=task_env or _windows_config(),
        **kwargs,
    )


def _tool(**kwargs: Any) -> models.SandboxTool:
    tool = models.SandboxTool()
    for key, value in kwargs.items():
        setattr(tool, key, value)
    return tool


class FakeAgsSdk:
    """Minimal stand-in for the Tencent Cloud AGS SDK client."""

    def __init__(self, tools: list[models.SandboxTool] | None = None) -> None:
        self.tools = (
            tools
            if tools is not None
            else [
                _tool(
                    ToolId="sdt-waa",
                    ToolName="win-tool",
                    ToolType="waa",
                    Status="ACTIVE",
                )
            ]
        )
        self.start_requests: list[Any] = []
        self.stop_requests: list[Any] = []
        self.token_requests: list[Any] = []
        self.describe_requests: list[Any] = []
        self.stop_error: Exception | None = None

    def DescribeSandboxToolList(self, request: Any) -> Any:
        self.describe_requests.append(request)
        tools = self.tools
        if request.ToolIds:
            selected = [t for t in tools if t.ToolId in request.ToolIds]
        else:
            start = request.Offset or 0
            selected = tools[start : start + (request.Limit or 20)]
        return SimpleNamespace(SandboxToolSet=selected, TotalCount=len(tools))

    def StartSandboxInstance(self, request: Any) -> Any:
        self.start_requests.append(request)
        return SimpleNamespace(Instance=SimpleNamespace(InstanceId="sbx-win-1"))

    def AcquireSandboxInstanceToken(self, request: Any) -> Any:
        self.token_requests.append(request)
        return SimpleNamespace(Token="tok", ExpiresAt="2099-01-01T00:00:00+00:00")

    def StopSandboxInstance(self, request: Any) -> None:
        self.stop_requests.append(request)
        if self.stop_error is not None:
            raise self.stop_error


def _install_fake_waa(
    monkeypatch: pytest.MonkeyPatch, server: FakeWaaServer
) -> list[AGSWaaClient]:
    created: list[AGSWaaClient] = []

    class FakeTransportWaa(AGSWaaClient):
        def __init__(self, domain, instance_id, token, request_timeout=120.0):
            super().__init__(domain, instance_id, token, request_timeout)
            self._client = httpx.AsyncClient(
                base_url=f"https://5000-{instance_id}.{domain}",
                transport=httpx.MockTransport(server.handle),
            )
            created.append(self)

    monkeypatch.setattr("harbor_ags.environment.AGSWaaClient", FakeTransportWaa)
    return created


async def _started_windows_environment(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> tuple[AGSEnvironment, FakeWaaServer, FakeAgsSdk]:
    _set_credentials(monkeypatch)
    monkeypatch.setenv("AGS_WINDOWS_TOOL", "sdt-waa")
    server = FakeWaaServer()
    _install_fake_waa(monkeypatch, server)
    sdk = FakeAgsSdk()
    environment = _create_environment(tmp_path)
    environment._ags = sdk
    await environment.start(False)
    return environment, server, sdk


def test_runner_script_creates_missing_cwd_before_starting():
    from harbor_ags.windows import RUNNER_PS1

    # Harbor's ensure_dirs exec runs with the task workdir as cwd before it
    # exists, so the runner must create the directory before Set-Location.
    assert "CreateDirectory($spec.cwd)" in RUNNER_PS1
    assert RUNNER_PS1.index("CreateDirectory($spec.cwd)") < RUNNER_PS1.index(
        "Set-Location -LiteralPath $spec.cwd"
    )
    assert "chcp 65001 >nul & " in RUNNER_PS1


def test_windows_options_schema_documents_windows_tool():
    schema = AGSEnvironment.options_schema()
    assert schema["properties"]["windows_tool"].get("description")
    assert AGSOptions(windows_tool="  sdt-waa ").windows_tool == "  sdt-waa "


def test_windows_task_uses_windows_tool_and_reports_windows_capability(
    monkeypatch, tmp_path
):
    _set_credentials(monkeypatch)
    monkeypatch.setenv("AGS_TOOL", "sdt-linux")
    monkeypatch.setenv("AGS_WINDOWS_TOOL", " sdt-waa ")
    environment = _create_environment(tmp_path)
    assert environment.capabilities.windows is True
    assert environment.capabilities.disable_internet is False
    assert environment.capabilities.network_allowlist is False
    assert environment._tool == "sdt-waa"
    request = environment._start_request(None)
    assert request.ToolId == "sdt-waa"
    assert request.AuthMode == "TOKEN"
    assert request.Timeout == "3600s"
    assert not request.StorageMounts
    assert request.CustomConfiguration is None
    assert request.Metadata[0].Name == "harbor.session_id"
    assert environment._remote_path("C:/logs/agent") == r"C:\logs\agent"
    assert environment._remote_path("sub/a.txt") == r"C:\app\sub\a.txt"


async def test_windows_resolve_image_returns_none(monkeypatch, tmp_path):
    _set_credentials(monkeypatch)
    environment = _create_environment(tmp_path, windows_tool="sdt-waa")
    assert await environment._resolve_image(False) is None
    assert await environment._resolve_image(True) is None


def test_linux_task_capabilities_remain_linux(monkeypatch, tmp_path):
    _set_credentials(monkeypatch)
    monkeypatch.setenv("AGS_ENVD_IMAGE", "registry.example.com/runtime/envd:0.5.14-oci")
    environment = _create_environment(
        tmp_path, task_env=EnvironmentConfig(workdir="/app"), tool="sdt-linux"
    )
    assert environment.capabilities.windows is False
    request = environment._start_request(None)
    assert request.StorageMounts[0].Name == "harbor-envd"


def test_windows_task_requires_windows_tool(monkeypatch, tmp_path):
    _set_credentials(monkeypatch)
    monkeypatch.setenv("AGS_TOOL", "sdt-linux")
    with pytest.raises(ValueError, match="windows_tool"):
        _create_environment(tmp_path)


def test_windows_task_accepts_linux_tool_alongside_for_shared_config(
    monkeypatch, tmp_path
):
    _set_credentials(monkeypatch)
    monkeypatch.setenv("AGS_TOOL", "sdt-linux")
    environment = _create_environment(tmp_path, windows_tool="sdt-waa")
    assert environment._tool == "sdt-waa"


def test_windows_preflight_accepts_windows_tool_without_envd_image(monkeypatch):
    _set_credentials(monkeypatch)
    monkeypatch.delenv("AGS_ENVD_IMAGE", raising=False)
    monkeypatch.setenv("AGS_WINDOWS_TOOL", "sdt-waa")
    AGSEnvironment.preflight()
    AGSEnvironment.preflight({"windows_tool": "sdt-waa"})

    monkeypatch.delenv("AGS_WINDOWS_TOOL")
    with pytest.raises(ValueError, match="AGS_TOOL"):
        AGSEnvironment.preflight()

    # A Linux tool still requires the envd Image Volume.
    with pytest.raises(ValueError, match="envd_image"):
        AGSEnvironment.preflight({"tool": "sdt-linux"})


def test_windows_preflight_rejects_missing_credentials(monkeypatch):
    monkeypatch.delenv("TENCENTCLOUD_SECRET_ID", raising=False)
    monkeypatch.setenv("AGS_WINDOWS_TOOL", "sdt-waa")
    with pytest.raises(SystemExit, match="TENCENTCLOUD_SECRET_ID"):
        AGSEnvironment.preflight()


def test_windows_task_rejects_docker_image(monkeypatch, tmp_path):
    _set_credentials(monkeypatch)
    with pytest.raises(ValueError, match="docker_image"):
        _create_environment(
            tmp_path,
            task_env=_windows_config(docker_image="registry.example.com/win:v1"),
            windows_tool="sdt-waa",
        )


def test_windows_task_rejects_dockerfile(monkeypatch, tmp_path):
    _set_credentials(monkeypatch)
    env_dir = tmp_path / "environment"
    env_dir.mkdir()
    (env_dir / "Dockerfile").write_text(
        "FROM mcr.microsoft.com/windows/servercore:ltsc2025\n"
    )
    with pytest.raises(ValueError, match="Dockerfile"):
        _create_environment(tmp_path, environment_dir=env_dir, windows_tool="sdt-waa")


@pytest.mark.parametrize(
    "resource_kwargs",
    [
        {"cpus": 2, "memory_mb": 4096},
        {"cpus": 2},
        {"memory_mb": 4096},
        {"storage_mb": 20480},
    ],
)
def test_windows_task_rejects_resource_overrides(
    monkeypatch, tmp_path, resource_kwargs
):
    _set_credentials(monkeypatch)
    with pytest.raises(ValueError, match="fixed resources"):
        _create_environment(
            tmp_path,
            task_env=_windows_config(**resource_kwargs),
            windows_tool="sdt-waa",
        )


def test_windows_task_rejects_resource_request_mode(monkeypatch, tmp_path):
    _set_credentials(monkeypatch)
    with pytest.raises(ValueError, match="ResourceMode.REQUEST"):
        _create_environment(
            tmp_path,
            task_env=_windows_config(cpus=2, memory_mb=4096),
            windows_tool="sdt-waa",
            cpu_enforcement_policy=ResourceMode.REQUEST,
        )


def test_windows_task_rejects_no_network_policy(monkeypatch, tmp_path):
    _set_credentials(monkeypatch)
    with pytest.raises(ValueError, match="no-network.*not supported"):
        _create_environment(
            tmp_path,
            task_env=_windows_config(network_mode="no-network"),
            windows_tool="sdt-waa",
            network_policy=NetworkPolicy(network_mode=NetworkMode.NO_NETWORK),
        )


def test_windows_task_rejects_allowlist_network_policy(monkeypatch, tmp_path):
    _set_credentials(monkeypatch)
    with pytest.raises(ValueError, match="allowlist.*not supported"):
        _create_environment(
            tmp_path,
            task_env=_windows_config(
                network_mode="allowlist", allowed_hosts=["example.com"]
            ),
            windows_tool="sdt-waa",
            network_policy=NetworkPolicy(
                network_mode=NetworkMode.ALLOWLIST,
                allowed_hosts=["example.com"],
            ),
        )


def test_windows_task_rejects_restricted_verifier_phase_policy(monkeypatch, tmp_path):
    _set_credentials(monkeypatch)
    with pytest.raises(ValueError, match="cannot change network policy after start"):
        _create_environment(
            tmp_path,
            windows_tool="sdt-waa",
            phase_network_policies=[NetworkPolicy(network_mode=NetworkMode.NO_NETWORK)],
        )


def test_windows_task_ignores_irrelevant_registry_options_with_warning(
    monkeypatch, tmp_path, caplog
):
    _set_credentials(monkeypatch)
    environment = _create_environment(
        tmp_path,
        windows_tool="sdt-waa",
        envd_image="registry.example.com/runtime/envd:v1",
        envd_image_registry_type="enterprise",
        user="root",
    )
    assert environment._windows is True
    assert environment._envd_image_registry_type == "enterprise"
    assert "Ignoring envd_image, envd_image_registry_type" in caplog.text
    assert "Ignoring user='root'" in caplog.text


def test_windows_relative_remote_path_without_workdir_raises(monkeypatch, tmp_path):
    _set_credentials(monkeypatch)
    environment = _create_environment(
        tmp_path, task_env=EnvironmentConfig(os="windows"), windows_tool="sdt-waa"
    )
    with pytest.raises(ValueError, match="workdir"):
        environment._remote_path("relative.txt")
    assert environment._remote_path("C:/logs/agent") == r"C:\logs\agent"


# ---------------------------------------------------------------------------
# Start / stop tests against the fake WAA service
# ---------------------------------------------------------------------------


async def test_windows_start_configures_desktop_and_stop_deletes_instance(
    monkeypatch, tmp_path, caplog
):
    caplog.set_level(logging.INFO)
    environment, server, sdk = await _started_windows_environment(monkeypatch, tmp_path)
    try:
        assert environment._sandbox_id == "sbx-win-1"
        assert environment._workdir == r"C:\app"
        assert environment._runner_ready is True
        assert server.files[RUNNER_PATH].decode("utf-8").startswith("param(")
        assert server.dirs >= {
            r"C:\ProgramData\harbor-exec",
            r"C:\logs\agent",
            r"C:\logs\verifier",
            r"C:\logs\artifacts",
            r"C:\tests",
            r"C:\solution",
            r"C:\runtime\skills",
            r"C:\app",
        }
        assert (
            environment._windows_info["os"]
            == "Microsoft Windows Server 2025 Datacenter"
        )
        assert environment._windows_info["user"] == "Docker"
        assert "AGS Windows sandbox: os=Microsoft Windows Server 2025" in caplog.text
        assert "user=Docker session=1 interactive=True" in caplog.text

        start_request = sdk.start_requests[0]
        assert start_request.ToolId == "sdt-waa"
        assert start_request.AuthMode == "TOKEN"
        assert not start_request.StorageMounts
        assert start_request.CustomConfiguration is None
        assert sdk.describe_requests[0].ToolIds == ["sdt-waa"]
        assert len(sdk.token_requests) == 1
    finally:
        await environment.stop(delete=True)

    assert environment._sandbox_id is None
    assert environment._waa is None
    assert environment._runner_ready is False
    assert sdk.stop_requests[0].InstanceId == "sbx-win-1"


async def test_windows_start_looks_up_tool_by_name_with_pagination(
    monkeypatch, tmp_path
):
    _set_credentials(monkeypatch)
    server = FakeWaaServer()
    _install_fake_waa(monkeypatch, server)
    tools = [
        _tool(
            ToolId=f"sdt-other-{i}",
            ToolName=f"other-{i}",
            ToolType="custom",
            Status="ACTIVE",
        )
        for i in range(100)
    ] + [
        _tool(
            ToolId="sdt-waa-id", ToolName="win-by-name", ToolType="waa", Status="ACTIVE"
        )
    ]
    sdk = FakeAgsSdk(tools=tools)
    environment = _create_environment(tmp_path, windows_tool="win-by-name")
    environment._ags = sdk
    await environment.start(False)
    try:
        assert len(sdk.describe_requests) == 2
        assert sdk.describe_requests[0].Offset == 0
        assert sdk.describe_requests[1].Offset == 100
        assert sdk.start_requests[0].ToolName == "win-by-name"
    finally:
        await environment.stop(delete=True)


@pytest.mark.parametrize(
    ("tool_type", "message"),
    [("custom", "ToolType 'waa'"), ("computer", "ToolType 'waa'")],
)
async def test_windows_start_rejects_non_waa_tool(
    monkeypatch, tmp_path, tool_type, message
):
    _set_credentials(monkeypatch)
    server = FakeWaaServer()
    _install_fake_waa(monkeypatch, server)
    sdk = FakeAgsSdk(
        tools=[
            _tool(ToolId="sdt-waa", ToolName="win", ToolType=tool_type, Status="ACTIVE")
        ]
    )
    environment = _create_environment(tmp_path, windows_tool="sdt-waa")
    environment._ags = sdk
    with pytest.raises(ValueError, match=message):
        await environment.start(False)
    assert not sdk.start_requests
    assert not sdk.stop_requests


async def test_windows_start_rejects_missing_or_inactive_tool(monkeypatch, tmp_path):
    _set_credentials(monkeypatch)
    server = FakeWaaServer()
    _install_fake_waa(monkeypatch, server)
    sdk = FakeAgsSdk(tools=[])
    environment = _create_environment(tmp_path, windows_tool="sdt-waa")
    environment._ags = sdk
    with pytest.raises(ValueError, match="not found"):
        await environment.start(False)

    sdk = FakeAgsSdk(
        tools=[
            _tool(ToolId="sdt-waa", ToolName="win", ToolType="waa", Status="CREATING")
        ]
    )
    environment = _create_environment(tmp_path, windows_tool="sdt-waa")
    environment._ags = sdk
    with pytest.raises(ValueError, match="CREATING"):
        await environment.start(False)


async def test_windows_start_retries_until_platform_service_is_ready(
    monkeypatch, tmp_path
):
    monkeypatch.setattr("harbor_ags.environment._WAA_READY_POLL_SEC", 0.01)
    _set_credentials(monkeypatch)
    server = FakeWaaServer()
    server.platform_failures = 3
    _install_fake_waa(monkeypatch, server)
    sdk = FakeAgsSdk()
    environment = _create_environment(tmp_path, windows_tool="sdt-waa")
    environment._ags = sdk
    await environment.start(False)
    try:
        assert environment._sandbox_id == "sbx-win-1"
    finally:
        await environment.stop(delete=True)


async def test_windows_start_rejects_non_windows_platform_and_cleans_up(
    monkeypatch, tmp_path
):
    _set_credentials(monkeypatch)
    server = FakeWaaServer()
    server.platform_name = "Linux"
    _install_fake_waa(monkeypatch, server)
    sdk = FakeAgsSdk()
    environment = _create_environment(tmp_path, windows_tool="sdt-waa")
    environment._ags = sdk
    with pytest.raises(RuntimeError, match="instead of Windows"):
        await environment.start(False)
    assert sdk.stop_requests[0].InstanceId == "sbx-win-1"
    assert environment._sandbox_id is None
    assert environment._waa is None


async def test_windows_start_rejects_bad_token_and_cleans_up(monkeypatch, tmp_path):
    _set_credentials(monkeypatch)
    server = FakeWaaServer()
    server.token_rejected = True
    _install_fake_waa(monkeypatch, server)
    sdk = FakeAgsSdk()
    environment = _create_environment(tmp_path, windows_tool="sdt-waa")
    environment._ags = sdk
    with pytest.raises(RuntimeError, match="rejected the access token"):
        await environment.start(False)
    assert sdk.stop_requests[0].InstanceId == "sbx-win-1"


async def test_windows_start_requires_interactive_desktop_session(
    monkeypatch, tmp_path
):
    _set_credentials(monkeypatch)
    server = FakeWaaServer()
    server.interactive = "False"
    _install_fake_waa(monkeypatch, server)
    sdk = FakeAgsSdk()
    environment = _create_environment(tmp_path, windows_tool="sdt-waa")
    environment._ags = sdk
    with pytest.raises(RuntimeError, match="interactive desktop session"):
        await environment.start(False)
    assert sdk.stop_requests


async def test_windows_start_uses_desktop_path_as_default_workdir(
    monkeypatch, tmp_path
):
    _set_credentials(monkeypatch)
    server = FakeWaaServer()
    _install_fake_waa(monkeypatch, server)
    sdk = FakeAgsSdk()
    environment = _create_environment(
        tmp_path, task_env=EnvironmentConfig(os="windows"), windows_tool="sdt-waa"
    )
    environment._ags = sdk
    await environment.start(False)
    try:
        assert environment._workdir == r"C:\Users\Docker\Desktop"
        assert r"C:\Users\Docker\Desktop" in server.dirs
    finally:
        await environment.stop(delete=True)


async def test_windows_start_uploads_environment_dir_to_workdir(monkeypatch, tmp_path):
    _set_credentials(monkeypatch)
    server = FakeWaaServer()
    _install_fake_waa(monkeypatch, server)
    sdk = FakeAgsSdk()
    env_dir = tmp_path / "environment"
    (env_dir / "子 目录").mkdir(parents=True)
    (env_dir / "子 目录" / "data 文件.txt").write_text("hello", encoding="utf-8")
    environment = _create_environment(
        tmp_path, environment_dir=env_dir, windows_tool="sdt-waa"
    )
    environment._ags = sdk
    await environment.start(False)
    try:
        assert server.files[r"C:\app\子 目录\data 文件.txt"].decode("utf-8") == "hello"
    finally:
        await environment.stop(delete=True)


async def test_windows_start_screenshot_failure_cleans_up(monkeypatch, tmp_path):
    _set_credentials(monkeypatch)
    server = FakeWaaServer()
    server.screenshot_bytes = b"not a png"
    _install_fake_waa(monkeypatch, server)
    sdk = FakeAgsSdk()
    environment = _create_environment(tmp_path, windows_tool="sdt-waa")
    environment._ags = sdk
    with pytest.raises(RuntimeError, match="PNG"):
        await environment.start(False)
    assert sdk.stop_requests


async def test_windows_stop_is_idempotent_for_terminal_instances(monkeypatch, tmp_path):
    environment, _server, sdk = await _started_windows_environment(
        monkeypatch, tmp_path
    )
    sdk.stop_error = TencentCloudSDKException(
        "UnsupportedOperation.SandboxInstance",
        "Instance sbx-win-1 is in TERMINATED state",
    )
    await environment.stop(delete=True)
    assert environment._sandbox_id is None


# ---------------------------------------------------------------------------
# Exec tests
# ---------------------------------------------------------------------------


async def test_windows_exec_runs_through_runner_with_cwd_env_and_unicode(
    monkeypatch, tmp_path
):
    environment, server, _sdk = await _started_windows_environment(
        monkeypatch, tmp_path
    )
    try:

        def behavior(spec: dict[str, Any]) -> dict[str, Any]:
            return {"rc": "7", "out": "中文输出\n", "err": "错误输出\n"}

        server.behavior = behavior
        callback_calls: list[tuple[str, str]] = []

        async def callback(text: str, stream: str) -> None:
            callback_calls.append((text, stream))

        result = await environment.exec(
            "echo 中文 & exit /b 7",
            cwd="sub dir",
            env={"HARBOR_TEST": "值-123"},
        )
        assert result == ExecResult(
            stdout="中文输出\n", stderr="错误输出\n", return_code=7
        )
        spec = server.specs[-1]
        assert spec["command"] == "echo 中文 & exit /b 7"
        assert spec["cwd"] == r"C:\app\sub dir"
        assert spec["env"] == {"HARBOR_TEST": "值-123"}
        # Job files are removed after the command finishes.
        assert not any(
            key.startswith(RUNNER_DIR + "\\")
            and key.endswith((".json", ".out", ".err", ".rc", ".pid"))
            for key in server.files
        )
    finally:
        await environment.stop(delete=True)


async def test_windows_exec_forwards_output_callback(monkeypatch, tmp_path):
    environment, server, _sdk = await _started_windows_environment(
        monkeypatch, tmp_path
    )
    try:
        server.behavior = lambda spec: {"rc": "0", "out": "hello\n", "err": "warn\n"}
        chunks: list[tuple[str, str]] = []

        async def callback(text: str, stream: str) -> None:
            chunks.append((text, stream))

        with environment.scoped_output_callback(callback):
            result = await environment.exec("echo hello")
        assert result.return_code == 0
        assert chunks == [("hello\n", "stdout"), ("warn\n", "stderr")]
    finally:
        await environment.stop(delete=True)


async def test_windows_exec_timeout_kills_process_tree(monkeypatch, tmp_path):
    environment, server, _sdk = await _started_windows_environment(
        monkeypatch, tmp_path
    )
    try:
        server.behavior = lambda spec: {"rc": "0", "hang": True, "pid": "4242"}
        started = time.monotonic()
        result = await environment.exec(
            "powershell -Command Start-Sleep 60", timeout_sec=1
        )
        elapsed = time.monotonic() - started
        assert result.return_code == 124
        assert "timed out after 1s" in result.stderr
        assert "Start-Sleep 60" in result.stderr
        assert result.stdout == "partial out\n"
        assert server.killed == ["4242"]
        assert elapsed < 8
    finally:
        await environment.stop(delete=True)


async def test_windows_exec_cancellation_kills_process_tree(monkeypatch, tmp_path):
    environment, server, _sdk = await _started_windows_environment(
        monkeypatch, tmp_path
    )
    try:
        server.behavior = lambda spec: {"rc": "0", "hang": True, "pid": "5555"}
        task = asyncio.create_task(environment.exec("long-running-command"))
        for _ in range(200):
            if server.pending:
                break
            await asyncio.sleep(0.01)
        assert server.pending
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert server.killed == ["5555"]
        assert not any(
            key.startswith(RUNNER_DIR + "\\")
            and key.endswith((".json", ".out", ".err", ".rc", ".pid"))
            for key in server.files
        )
    finally:
        await environment.stop(delete=True)


async def test_windows_exec_runner_error_raises(monkeypatch, tmp_path):
    environment, server, _sdk = await _started_windows_environment(
        monkeypatch, tmp_path
    )
    try:
        server.behavior = lambda spec: {
            "rc": "runner-error",
            "err": "runner error: Cannot find path C:\\missing",
        }
        with pytest.raises(RuntimeError, match="runner error: Cannot find path"):
            await environment.exec("echo hi", cwd="C:\\missing")
    finally:
        await environment.stop(delete=True)


async def test_windows_exec_ignores_user_override_with_warning(
    monkeypatch, tmp_path, caplog
):
    environment, server, _sdk = await _started_windows_environment(
        monkeypatch, tmp_path
    )
    try:
        server.behavior = lambda spec: {"rc": "0", "out": "Docker\n", "err": ""}
        result = await environment.exec("whoami", user="root")
        assert result.return_code == 0
        await environment.exec("whoami", user="root")
        assert caplog.text.count("AGS Windows ignores exec user='root'") == 1
    finally:
        await environment.stop(delete=True)


# ---------------------------------------------------------------------------
# File transfer tests
# ---------------------------------------------------------------------------


async def test_windows_upload_file_creates_parent_and_downloads(monkeypatch, tmp_path):
    environment, server, _sdk = await _started_windows_environment(
        monkeypatch, tmp_path
    )
    try:
        source = tmp_path / "local 文件.txt"
        source.write_text("内容 123\n", encoding="utf-8")
        await environment.upload_file(source, r"sub 目录\中文 文件.txt")
        remote = r"C:\app\sub 目录\中文 文件.txt"
        assert server.files[remote].decode("utf-8") == "内容 123\n"
        assert r"C:\app\sub 目录" in server.dirs

        server.files[r"C:\logs\verifier\reward.txt"] = b"1\n"
        target = tmp_path / "out" / "reward.txt"
        await environment.download_file("C:/logs/verifier/reward.txt", target)
        assert target.read_bytes() == b"1\n"

        with pytest.raises(FileNotFoundError):
            await environment.download_file("C:/logs/verifier/missing.txt", target)
    finally:
        await environment.stop(delete=True)


async def test_windows_upload_dir_and_download_dir_roundtrip_unicode(
    monkeypatch, tmp_path
):
    environment, server, _sdk = await _started_windows_environment(
        monkeypatch, tmp_path
    )
    try:
        source = tmp_path / "src"
        (source / "中文 目录").mkdir(parents=True)
        (source / "中文 目录" / "文件 1.bin").write_bytes(bytes(range(256)))
        (source / "top.txt").write_text("top", encoding="utf-8")
        (source / "空 目录").mkdir()

        await environment.upload_dir(source, "C:/solution")
        assert server.files[r"C:\solution\中文 目录\文件 1.bin"] == bytes(range(256))
        assert server.files[r"C:\solution\top.txt"] == b"top"
        assert r"C:\solution\空 目录" in server.dirs
        assert not any(key.endswith(".zip") for key in server.files)
        assert not any(
            key.endswith(".ps1") and "runner" not in key.lower() for key in server.files
        )

        # Download a directory containing unicode/space names and an empty dir.
        server.files[r"C:\logs\verifier\中文 结果\reward 文件.txt"] = b"1\n"
        server.dirs.add(r"C:\logs\verifier\中文 结果")
        server.dirs.add(r"C:\logs\verifier\空 目录")
        target = tmp_path / "verifier-out"
        await environment.download_dir("C:/logs/verifier", target)
        assert (target / "中文 结果" / "reward 文件.txt").read_bytes() == b"1\n"
        assert (target / "空 目录").is_dir()
        assert not any(key.endswith(".zip") for key in server.files)
    finally:
        await environment.stop(delete=True)


async def test_windows_download_dir_missing_source_raises(monkeypatch, tmp_path):
    environment, server, _sdk = await _started_windows_environment(
        monkeypatch, tmp_path
    )
    try:

        def on_ps_script(script: str) -> tuple[str, str, str]:
            return "1", "", "directory not found: C:\\missing"

        original = server._run_ps_script

        def wrapped(script: str) -> tuple[str, str, str]:
            if "CreateFromDirectory" in script:
                return on_ps_script(script)
            return original(script)

        server._run_ps_script = wrapped  # type: ignore[method-assign]
        with pytest.raises(RuntimeError, match="directory not found"):
            await environment.download_dir("C:/missing", tmp_path / "out")
        assert not any(key.endswith(".zip") for key in server.files)
    finally:
        await environment.stop(delete=True)


async def test_windows_upload_dir_zip_escape_is_rejected(monkeypatch, tmp_path):
    environment, server, _sdk = await _started_windows_environment(
        monkeypatch, tmp_path
    )
    try:
        original = server._run_ps_script

        def wrapped(script: str) -> tuple[str, str, str]:
            if "OpenRead" in script:
                return "1", "", "zip entry escapes target: ../evil.txt"
            return original(script)

        server._run_ps_script = wrapped  # type: ignore[method-assign]
        source = tmp_path / "src"
        source.mkdir()
        (source / "a.txt").write_text("a")
        with pytest.raises(RuntimeError, match="zip entry escapes target"):
            await environment.upload_dir(source, "C:/solution")
        assert not any(key.endswith(".zip") for key in server.files)
    finally:
        await environment.stop(delete=True)
