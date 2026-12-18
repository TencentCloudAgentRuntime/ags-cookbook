# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Tencent.
# Modified to exercise Harbor external-provider loading.
import asyncio
import base64
import json
import struct
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from harbor.environments.base import ExecResult, SandboxBuildFailedError
from harbor.environments.factory import EnvironmentFactory
from harbor.models.task.config import EnvironmentConfig
from harbor.models.trial.config import (
    EnvironmentConfig as TrialEnvironmentConfig,
)
from harbor.models.trial.config import ResourceMode
from harbor.models.trial.paths import TrialPaths
from tencentcloud.common.exception.tencent_cloud_sdk_exception import (
    TencentCloudSDKException,
)

from harbor_ags.envd import AGSEnvdClient
from harbor_ags.environment import AGSEnvironment, AGSOptions
from harbor_ags.image import _docker, build_image


@pytest.fixture(autouse=True)
def envd_image(monkeypatch):
    monkeypatch.setenv("AGS_ENVD_IMAGE", "registry.example.com/runtime/envd:0.5.14-oci")


def test_external_provider_cli_and_config_loading(monkeypatch, tmp_path):
    from harbor.cli.utils import resolve_environment_spec

    import_path = "harbor_ags.environment:AGSEnvironment"
    assert resolve_environment_spec(import_path) == (None, import_path)
    for name, value in {
        "TENCENTCLOUD_SECRET_ID": "test-id",
        "TENCENTCLOUD_SECRET_KEY": "test-key",
        "AGS_REGION": "ap-guangzhou",
    }.items():
        monkeypatch.setenv(name, value)
    config = TrialEnvironmentConfig(
        import_path=import_path,
        kwargs={
            "tool": "sdt-example",
            "sandbox_timeout_sec": 600,
            "envd_image": "registry.example.com/override/envd:v1",
            "envd_image_registry_type": "enterprise",
        },
    )
    environment = EnvironmentFactory.create_environment_from_config(
        config,
        environment_dir=tmp_path / "environment",
        environment_name="test",
        session_id="test__external",
        trial_paths=TrialPaths(trial_dir=tmp_path),
        task_env_config=EnvironmentConfig(),
    )
    assert environment.type() == "ags"
    assert isinstance(environment, AGSEnvironment)
    assert environment._sandbox_timeout_sec == 600
    request = environment._start_request(None)
    assert request.ToolId == "sdt-example"
    assert (
        request.StorageMounts[0].StorageSource.Image.Reference
        == "registry.example.com/override/envd:v1"
    )
    assert (
        request.StorageMounts[0].StorageSource.Image.ImageRegistryType == "enterprise"
    )


def test_ags_preflight_accepts_environment_options(monkeypatch):
    monkeypatch.setenv("TENCENTCLOUD_SECRET_ID", "test-id")
    monkeypatch.setenv("TENCENTCLOUD_SECRET_KEY", "test-key")
    monkeypatch.setenv("AGS_REGION", "ap-guangzhou")

    EnvironmentFactory.run_preflight(
        type=None,
        import_path="harbor_ags.environment:AGSEnvironment",
        kwargs={"tool": "sdt-example", "sandbox_timeout_sec": 600},
    )


@pytest.mark.parametrize("timeout", [1, 60, 299, 86401])
def test_ags_preflight_validates_options_before_credentials(monkeypatch, timeout):
    monkeypatch.delenv("TENCENTCLOUD_SECRET_ID", raising=False)
    with pytest.raises(ValueError, match="sandbox_timeout_sec"):
        EnvironmentFactory.run_preflight(
            type=None,
            import_path="harbor_ags.environment:AGSEnvironment",
            kwargs={"sandbox_timeout_sec": timeout},
        )

    with pytest.raises(SystemExit, match="TENCENTCLOUD_SECRET_ID"):
        EnvironmentFactory.run_preflight(
            type=None, import_path="harbor_ags.environment:AGSEnvironment"
        )


def test_ags_factory_builds_cloud_sdk_request(monkeypatch, tmp_path):
    for key, value in {
        "TENCENTCLOUD_SECRET_ID": "test-id",
        "TENCENTCLOUD_SECRET_KEY": "test-key",
        "AGS_REGION": "ap-guangzhou",
        "AGS_TOOL": "sdt-example",
    }.items():
        monkeypatch.setenv(key, value)
    monkeypatch.delenv("AGS_REGISTRY_REPOSITORY", raising=False)
    environment = EnvironmentFactory.create_environment_from_import_path(
        "harbor_ags.environment:AGSEnvironment",
        environment_dir=tmp_path / "environment",
        environment_name="test",
        session_id="test__env",
        trial_paths=TrialPaths(trial_dir=tmp_path),
        task_env_config=EnvironmentConfig(
            cpus=1,
            memory_mb=2048,
            storage_mb=8192,
            env={"TASK_ENV": "set"},
        ),
    )
    assert isinstance(environment, AGSEnvironment)

    request = environment._start_request("registry.example.com/team/image:v1")
    assert request.ToolId == "sdt-example"
    assert request.AuthMode == "TOKEN"
    assert request.Metadata[0].Name == "harbor.session_id"
    assert request.CustomConfiguration.ImageRegistryType == "personal"
    assert request.CustomConfiguration.Command == ["/opt/harbor-envd/usr/bin/envd"]
    mount = request.StorageMounts[0]
    assert mount.Name == "harbor-envd"
    assert mount.MountPath == "/opt/harbor-envd"
    assert mount.ReadOnly is True
    assert (
        mount.StorageSource.Image.Reference
        == "registry.example.com/runtime/envd:0.5.14-oci"
    )
    assert mount.StorageSource.Image.ImageRegistryType == "personal"
    assert request.CustomConfiguration.Resources.Storage == "10Gi"
    assert request.CustomConfiguration.Env[0].Value == "set"


@pytest.mark.parametrize(
    ("task_env", "extra_kwargs"),
    [
        (EnvironmentConfig(cpus=None, memory_mb=None, storage_mb=8192), {}),
        (EnvironmentConfig(cpus=2, memory_mb=None, storage_mb=None), {}),
        (EnvironmentConfig(cpus=None, memory_mb=2048, storage_mb=None), {}),
        (
            EnvironmentConfig(cpus=1, memory_mb=2048, storage_mb=8192),
            {"cpu_enforcement_policy": ResourceMode.IGNORE},
        ),
        (
            EnvironmentConfig(cpus=1, memory_mb=2048, storage_mb=8192),
            {"memory_enforcement_policy": ResourceMode.IGNORE},
        ),
    ],
)
def test_partial_resources_omit_resources_and_warn(
    monkeypatch, tmp_path, caplog, task_env, extra_kwargs
):
    for key, value in {
        "TENCENTCLOUD_SECRET_ID": "test-id",
        "TENCENTCLOUD_SECRET_KEY": "test-key",
        "AGS_REGION": "ap-guangzhou",
        "AGS_TOOL": "sdt-example",
    }.items():
        monkeypatch.setenv(key, value)
    monkeypatch.delenv("AGS_REGISTRY_REPOSITORY", raising=False)
    environment = EnvironmentFactory.create_environment_from_import_path(
        "harbor_ags.environment:AGSEnvironment",
        environment_dir=tmp_path / "environment",
        environment_name="test",
        session_id="test__partial_res",
        trial_paths=TrialPaths(trial_dir=tmp_path),
        task_env_config=task_env,
        **extra_kwargs,
    )
    assert isinstance(environment, AGSEnvironment)
    request = environment._start_request(None)
    assert request.CustomConfiguration.Resources is None
    assert "requires both CPU and Memory" in caplog.text


@pytest.mark.parametrize(
    ("task_env", "extra_kwargs"),
    [
        (
            EnvironmentConfig(cpus=2, memory_mb=2048),
            {
                "cpu_enforcement_policy": ResourceMode.REQUEST,
                "memory_enforcement_policy": ResourceMode.IGNORE,
            },
        ),
        (
            EnvironmentConfig(cpus=None, memory_mb=2048),
            {"memory_enforcement_policy": ResourceMode.REQUEST},
        ),
    ],
)
def test_explicit_request_with_missing_pair_raises_value_error(
    monkeypatch, tmp_path, task_env, extra_kwargs
):
    for key, value in {
        "TENCENTCLOUD_SECRET_ID": "test-id",
        "TENCENTCLOUD_SECRET_KEY": "test-key",
        "AGS_REGION": "ap-guangzhou",
        "AGS_TOOL": "sdt-example",
    }.items():
        monkeypatch.setenv(key, value)
    monkeypatch.delenv("AGS_REGISTRY_REPOSITORY", raising=False)
    with pytest.raises(ValueError, match="requires both cpus and memory_mb"):
        EnvironmentFactory.create_environment_from_import_path(
            "harbor_ags.environment:AGSEnvironment",
            environment_dir=tmp_path / "environment",
            environment_name="test",
            session_id="test__explicit_res",
            trial_paths=TrialPaths(trial_dir=tmp_path),
            task_env_config=task_env,
            **extra_kwargs,
        )


def test_init_raises_value_error_not_system_exit_on_missing_credentials(
    monkeypatch, tmp_path
):
    monkeypatch.delenv("TENCENTCLOUD_SECRET_ID", raising=False)
    with pytest.raises(SystemExit, match="TENCENTCLOUD_SECRET_ID"):
        AGSEnvironment.preflight()
    with pytest.raises(ValueError, match="TENCENTCLOUD_SECRET_ID"):
        EnvironmentFactory.create_environment_from_import_path(
            "harbor_ags.environment:AGSEnvironment",
            environment_dir=tmp_path / "environment",
            environment_name="test",
            session_id="test__missing_cred",
            trial_paths=TrialPaths(trial_dir=tmp_path),
            task_env_config=EnvironmentConfig(),
        )


def _frame(body: dict, flags: int = 0) -> bytes:
    payload = json.dumps(body).encode()
    return struct.pack(">BI", flags, len(payload)) + payload


@pytest.fixture
def running_environment(monkeypatch, tmp_path):
    for name, value in {
        "TENCENTCLOUD_SECRET_ID": "test-id",
        "TENCENTCLOUD_SECRET_KEY": "test-key",
        "AGS_REGION": "ap-guangzhou",
    }.items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv("AGS_REGISTRY_REPOSITORY", raising=False)
    environment = EnvironmentFactory.create_environment_from_import_path(
        "harbor_ags.environment:AGSEnvironment",
        environment_dir=tmp_path / "environment",
        environment_name="test",
        session_id="test__cleanup",
        trial_paths=TrialPaths(trial_dir=tmp_path),
        task_env_config=EnvironmentConfig(),
        tool="sdt-example",
    )
    environment._sandbox_id = "test-instance"
    environment._access_token = "test-token"
    environment._token_expires_at = 123456789
    environment._envd = Mock(aclose=AsyncMock())
    environment._ags = Mock()
    return environment


async def test_stop_sandbox_after_envd_close_failure(running_environment, caplog):
    environment = running_environment
    environment._envd.aclose.side_effect = OSError("transport close failed")

    await environment.stop(delete=True)

    environment._ags.StopSandboxInstance.assert_called_once()
    request = environment._ags.StopSandboxInstance.call_args.args[0]
    assert request.InstanceId == "test-instance"
    assert environment._sandbox_id is None
    assert environment._envd is None
    assert environment._access_token == ""
    assert environment._token_expires_at == 0
    assert "Could not close the AGS envd client" in caplog.text


async def test_stop_sandbox_can_retry_cloud_failure(running_environment):
    environment = running_environment
    environment._ags.StopSandboxInstance.side_effect = [
        TencentCloudSDKException("InternalError", "retry later"),
        None,
    ]
    with pytest.raises(TencentCloudSDKException, match="InternalError"):
        await environment.stop(delete=True)
    assert environment._sandbox_id == "test-instance"

    await environment.stop(delete=True)

    assert environment._ags.StopSandboxInstance.call_count == 2
    assert environment._sandbox_id is None


@pytest.mark.parametrize(
    "message",
    [
        "Instance test-instance is in STOPPED state, only RUNNING instances can be stopped",
        "Instance test-instance is in TERMINATED state",
        "Instance test-instance is in DELETED state",
        "Sandbox instance is already stopped",
        "Stopped sandbox instance cannot be stopped",
    ],
)
async def test_stop_sandbox_treats_already_stopped_as_idempotent(
    running_environment, message
):
    environment = running_environment
    environment._ags.StopSandboxInstance.side_effect = TencentCloudSDKException(
        "UnsupportedOperation.SandboxInstance",
        message,
    )

    await environment.stop(delete=True)
    assert environment._sandbox_id is None


@pytest.mark.parametrize(
    "message",
    [
        "Instance test-instance is in STARTING state, only RUNNING instances can be stopped",
        "Instance test-instance is in STOPPING state, only RUNNING instances can be stopped",
        "Only RUNNING instances can be stopped",
    ],
)
async def test_stop_sandbox_reraises_non_terminal_unsupported_operation(
    running_environment, message
):
    environment = running_environment
    environment._ags.StopSandboxInstance.side_effect = TencentCloudSDKException(
        "UnsupportedOperation.SandboxInstance",
        message,
    )

    with pytest.raises(TencentCloudSDKException, match="UnsupportedOperation"):
        await environment.stop(delete=True)
    assert environment._sandbox_id == "test-instance"


class _FragmentedStream(httpx.AsyncByteStream):
    def __init__(self, data: bytes):
        self._data = data

    async def __aiter__(self):
        for start in range(0, len(self._data), 7):
            yield self._data[start : start + 7]


@asynccontextmanager
async def _mock_envd(monkeypatch, handle):
    envd = AGSEnvdClient(
        "ap-guangzhou.tencentags.com",
        "test",
        AsyncMock(return_value="instance-token"),
        30,
    )
    await envd.aclose()
    monkeypatch.setattr(
        envd,
        "_client",
        httpx.AsyncClient(
            base_url="https://49983-test.ap-guangzhou.tencentags.com",
            transport=httpx.MockTransport(handle),
        ),
    )
    try:
        yield envd
    finally:
        await envd.aclose()


async def test_ags_envd_exec_decodes_chunks_and_reports_exit_status(monkeypatch):
    def handle(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/process.Process/Start"
        assert request.headers["X-Access-Token"] == "instance-token"
        assert request.headers["Authorization"] == "Basic cm9vdDo="
        body = json.loads(request.content[5:])
        assert body["stdin"] is False
        process = body["process"]
        assert process["cwd"] == "/app"
        assert process["envs"] == {"TASK": "yes"}
        assert process["args"] == ["-c", "test command"]

        text = "你好".encode()
        parts = (
            {"stdout": base64.b64encode(text[:2]).decode()},
            {"stdout": base64.b64encode(text[2:]).decode()},
            {"stderr": base64.b64encode(b"error").decode()},
        )
        data = b"".join(_frame({"event": {"data": part}}) for part in parts)
        data += _frame({"event": {"end": {"exitCode": 7, "error": "exit status 7"}}})
        data += _frame({}, flags=2)
        return httpx.Response(200, stream=_FragmentedStream(data))

    callback = AsyncMock()
    async with _mock_envd(monkeypatch, handle) as envd:
        result = await envd.run(
            "test command",
            cwd="/app",
            user="root",
            env={"TASK": "yes"},
            timeout=15,
            callback=callback,
        )
    assert (result.stdout, result.stderr, result.return_code) == ("你好", "error", 7)
    callback.assert_any_await("你好", "stdout")
    callback.assert_any_await("error", "stderr")


@pytest.mark.parametrize(
    ("timeout", "end", "expected"),
    [
        (0, {"exited": True, "status": "exit status 0"}, 0),
        (-1, {"exit_code": 6}, 6),
        (None, {"status": "exit status 8", "error": "exit status 8"}, 8),
        (None, {"status": "terminated by signal 15"}, 143),
    ],
)
async def test_ags_envd_exit_status_without_positive_timeout(
    monkeypatch, timeout, end, expected
):
    def handle(request: httpx.Request) -> httpx.Response:
        assert "Connect-Timeout-Ms" not in request.headers
        assert request.url.path == "/process.Process/Start"
        return httpx.Response(
            200, content=_frame({"event": {"end": end}}) + _frame({}, flags=2)
        )

    async with _mock_envd(monkeypatch, handle) as envd:
        result = await envd.run(
            "test", cwd=None, user="root", env=None, timeout=timeout, callback=None
        )
    assert result.return_code == expected
    assert result.stderr == ""


async def test_ags_envd_does_not_treat_missing_exit_code_as_success(monkeypatch):
    def handle(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/process.Process/Start"
        return httpx.Response(
            200, content=_frame({"event": {"end": {}}}) + _frame({}, flags=2)
        )

    async with _mock_envd(monkeypatch, handle) as envd:
        with pytest.raises(RuntimeError, match="did not report a command exit code"):
            await envd.run(
                "test", cwd=None, user="root", env=None, timeout=None, callback=None
            )


async def test_ags_envd_does_not_signal_when_start_is_rejected(monkeypatch):
    def handle(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/process.Process/Start"
        return httpx.Response(
            200,
            content=_frame(
                {"error": {"code": "unauthenticated", "message": "invalid username"}},
                flags=2,
            ),
        )

    async with _mock_envd(monkeypatch, handle) as envd:
        with pytest.raises(RuntimeError, match="invalid username"):
            await envd.run(
                "test", cwd=None, user="root", env=None, timeout=None, callback=None
            )


@pytest.mark.parametrize("failure", ["cancelled", "timeout", "callback", "disconnect"])
async def test_ags_envd_aborts_incomplete_commands(monkeypatch, failure):
    tag = None
    signalled = False
    started = asyncio.Event()

    class IncompleteStream(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield _frame({"event": {"start": {"pid": 42}}})
            yield _frame({"event": {"data": {"stdout": "YQ=="}}})
            if failure != "disconnect":
                await asyncio.Future()

    def handle(request: httpx.Request) -> httpx.Response:
        nonlocal tag, signalled
        if request.url.path == "/process.Process/Start":
            tag = json.loads(request.content[5:])["tag"]
            return httpx.Response(200, stream=IncompleteStream())
        assert request.url.path == "/process.Process/SendSignal"
        assert request.headers["Authorization"] == "Basic cm9vdDo="
        assert request.headers["X-Access-Token"] == "instance-token"
        assert json.loads(request.content) == {
            "process": {"pid": 42},
            "signal": "SIGNAL_SIGKILL",
        }
        signalled = True
        return httpx.Response(200, json={})

    async def callback(text, stream):
        started.set()
        if failure == "callback":
            raise ValueError("callback failed")

    expected = {
        "cancelled": asyncio.CancelledError,
        "timeout": TimeoutError,
        "callback": ValueError,
        "disconnect": RuntimeError,
    }[failure]
    async with _mock_envd(monkeypatch, handle) as envd:
        run = envd.run(
            "test command",
            cwd=None,
            user="root",
            env=None,
            timeout=0.05 if failure == "timeout" else None,
            callback=callback,
        )
        with pytest.raises(expected):
            if failure == "cancelled":
                task = asyncio.create_task(run)
                await asyncio.wait_for(started.wait(), timeout=2)
                task.cancel()
                await task
            else:
                await run
    assert signalled


async def test_ags_envd_aborts_by_tag_when_start_event_never_arrives(monkeypatch):
    tag = None
    signalled = False

    class SilentStream(httpx.AsyncByteStream):
        async def __aiter__(self):
            await asyncio.Future()
            yield b""

    def handle(request: httpx.Request) -> httpx.Response:
        nonlocal tag, signalled
        if request.url.path == "/process.Process/Start":
            tag = json.loads(request.content[5:])["tag"]
            return httpx.Response(200, stream=SilentStream())
        assert request.url.path == "/process.Process/SendSignal"
        assert json.loads(request.content) == {
            "process": {"tag": tag},
            "signal": "SIGNAL_SIGKILL",
        }
        signalled = True
        return httpx.Response(200, json={})

    async with _mock_envd(monkeypatch, handle) as envd:
        with pytest.raises(TimeoutError):
            await envd.run(
                "test command",
                cwd=None,
                user="root",
                env=None,
                timeout=0.05,
                callback=None,
            )
    assert signalled


@pytest.mark.parametrize("legacy", [False, True])
async def test_ags_envd_upload_streams_binary_and_remembers_legacy_format(
    monkeypatch, tmp_path, legacy
):
    contents = bytes(range(256)) * 3000
    path = tmp_path / "binary"
    path.write_bytes(contents)
    uploads = []

    def handle(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/files"
        assert request.url.params["path"] == "/remote/binary"
        assert request.url.params["username"] == "root"
        assert request.headers["X-Access-Token"] == "instance-token"
        content_type = request.headers["Content-Type"]
        if content_type == "application/octet-stream":
            uploads.append("raw")
            assert int(request.headers["Content-Length"]) == len(contents)
            assert request.content == contents
            if legacy:
                return httpx.Response(
                    500,
                    json={
                        "message": "error parsing multipart form: request Content-Type isn't multipart/form-data"
                    },
                )
        else:
            uploads.append("multipart")
            assert content_type.startswith("multipart/form-data;")
            assert contents in request.content
        return httpx.Response(200)

    async with _mock_envd(monkeypatch, handle) as envd:
        await envd.upload_file(path, "/remote/binary")
        await envd.upload_file(path, "/remote/binary")
    assert uploads == (["raw", "multipart", "multipart"] if legacy else ["raw", "raw"])


async def test_ags_envd_upload_surfaces_write_error_without_resending(
    monkeypatch, tmp_path
):
    path = tmp_path / "file"
    path.write_bytes(b"data")
    requests = []

    def handle(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(500, json={"message": "no space left on device"})

    async with _mock_envd(monkeypatch, handle) as envd:
        with pytest.raises(httpx.HTTPStatusError, match="no space left on device"):
            await envd.upload_file(path, "/remote/file")
    assert len(requests) == 1


async def test_ags_envd_failed_download_preserves_existing_file(monkeypatch, tmp_path):
    target = tmp_path / "download"
    target.write_bytes(b"existing data")

    class BrokenDownload(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b"partial" * (64 * 1024)
            raise httpx.ReadError("connection lost")

    def handle(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        return httpx.Response(200, stream=BrokenDownload())

    async with _mock_envd(monkeypatch, handle) as envd:
        with pytest.raises(httpx.ReadError, match="connection lost"):
            await envd.download_file("/remote/file", target)
    assert target.read_bytes() == b"existing data"
    assert list(tmp_path.iterdir()) == [target]


async def test_ags_image_build_uses_task_context_and_pins_pushed_digest(
    monkeypatch, tmp_path
):
    dockerfile = tmp_path / "Dockerfile"
    dockerfile.write_text("FROM ubuntu:24.04\nCOPY input /app/input\n")
    (tmp_path / "Dockerfile.dockerignore").write_text("excluded\n")
    tag = "registry.example.com/team/image:harbor-test"
    digest = "sha256:" + "a" * 64

    async def docker(*args: str, check: bool = True) -> bool:
        assert args[0] == "build"
        assert "--platform=linux/amd64" in args
        assert "--push" in args
        assert "--no-cache" in args
        assert args[-1] == str(tmp_path)
        build_file = Path(args[args.index("--file") + 1])
        assert build_file == dockerfile
        assert build_file.read_text() == "FROM ubuntu:24.04\nCOPY input /app/input\n"
        assert (
            build_file.with_name("Dockerfile.dockerignore").read_text() == "excluded\n"
        )
        Path(args[args.index("--metadata-file") + 1]).write_text(
            json.dumps({"containerimage.digest": digest})
        )
        return True

    monkeypatch.setattr("harbor_ags.image._docker", docker)
    assert (
        await build_image(
            context=tmp_path,
            dockerfile=dockerfile,
            tag=tag,
            force_build=True,
        )
        == f"{tag}@{digest}"
    )


@pytest.mark.parametrize(
    "image",
    [
        "",
        "registry.example.com/envd",
        "envd:",
        "registry.example.com/envd@sha256:",
        "envd:v1\nUSER root",
    ],
)
def test_preflight_rejects_missing_or_invalid_envd_image(monkeypatch, image):
    monkeypatch.setenv("TENCENTCLOUD_SECRET_ID", "test-id")
    monkeypatch.setenv("TENCENTCLOUD_SECRET_KEY", "test-key")
    monkeypatch.setenv("AGS_REGION", "ap-guangzhou")
    monkeypatch.setenv("AGS_TOOL", "sdt-example")
    monkeypatch.setenv("AGS_ENVD_IMAGE", image)
    with pytest.raises(ValueError, match="envd|ENVD"):
        AGSEnvironment.preflight()


def test_preflight_validates_tool_domain_endpoint_and_repository(monkeypatch, tmp_path):
    monkeypatch.setenv("TENCENTCLOUD_SECRET_ID", " test-id ")
    monkeypatch.setenv("TENCENTCLOUD_SECRET_KEY", " test-key ")
    monkeypatch.setenv("AGS_REGION", " ap-guangzhou ")
    monkeypatch.delenv("AGS_TOOL", raising=False)
    monkeypatch.setenv("AGS_DOMAIN", "")
    monkeypatch.setenv("AGS_ENDPOINT", "")
    monkeypatch.delenv("AGS_REGISTRY_REPOSITORY", raising=False)

    with pytest.raises(ValueError, match="AGS_TOOL"):
        AGSEnvironment.preflight()

    monkeypatch.setenv("AGS_TOOL", " sdt-example ")
    AGSEnvironment.preflight()

    monkeypatch.setenv("AGS_DOMAIN", "https://ap-guangzhou.tencentags.com")
    with pytest.raises(ValueError, match="AGS_DOMAIN"):
        AGSEnvironment.preflight()
    monkeypatch.setenv("AGS_DOMAIN", "")

    monkeypatch.setenv("AGS_REGISTRY_REPOSITORY", "registry.example.com/ns/repo:tag")
    with pytest.raises(ValueError, match="registry_repository"):
        AGSEnvironment.preflight()

    monkeypatch.setenv("AGS_REGISTRY_REPOSITORY", " registry.example.com/ns/repo ")
    environment = EnvironmentFactory.create_environment_from_import_path(
        "harbor_ags.environment:AGSEnvironment",
        environment_dir=tmp_path / "environment",
        environment_name="test",
        session_id="test__trim",
        trial_paths=TrialPaths(trial_dir=tmp_path),
        task_env_config=EnvironmentConfig(),
    )
    assert isinstance(environment, AGSEnvironment)
    assert environment._domain == "ap-guangzhou.tencentags.com"
    assert environment._tool == "sdt-example"
    assert environment._repository == "registry.example.com/ns/repo"
    assert environment._ags.credential.secretId == "test-id"
    assert environment._ags.credential.secretKey == "test-key"

    with pytest.raises(ValueError, match="request_timeout_sec"):
        AGSEnvironment.preflight({"request_timeout_sec": 1})


async def test_prebuilt_image_is_used_without_building(
    running_environment, monkeypatch
):
    environment = running_environment
    environment.task_env_config.docker_image = "registry.example.com/task:v1"
    environment._repository = "registry.example.com/builds"
    build = AsyncMock()
    monkeypatch.setattr("harbor_ags.environment.build_image", build)
    assert await environment._resolve_image(False) == "registry.example.com/task:v1"
    assert await environment._resolve_image(True) == "registry.example.com/task:v1"
    build.assert_not_called()


async def test_force_build_uses_original_dockerfile_and_separate_cache(
    running_environment, monkeypatch
):
    environment = running_environment
    environment.environment_dir.mkdir()
    environment._dockerfile.write_text("FROM ubuntu:24.04\nUSER 10001\n")
    environment.task_env_config.docker_image = "registry.example.com/task:v1"
    environment._repository = "registry.example.com/builds"
    build = AsyncMock(return_value="registry.example.com/builds:built")
    monkeypatch.setattr("harbor_ags.environment.build_image", build)
    assert await environment._resolve_image(True) == "registry.example.com/builds:built"
    kwargs = build.call_args.kwargs
    assert kwargs["dockerfile"] == environment._dockerfile
    assert kwargs["force_build"] is True
    assert "base_image" not in kwargs


def test_tool_default_image_still_gets_envd_volume(running_environment):
    request = running_environment._start_request(None)
    assert request.CustomConfiguration.Image is None
    assert request.CustomConfiguration.Command == ["/opt/harbor-envd/usr/bin/envd"]
    assert len(request.StorageMounts) == 1


async def test_command_user_precedence_and_relative_paths(running_environment):
    environment = running_environment
    environment._workdir = "/opt/app/work"
    environment._run = AsyncMock()
    await environment.exec("id")
    assert environment._run.call_args.kwargs["user"] is None
    environment._user = "app"
    await environment.exec("id", cwd="child")
    assert environment._run.call_args.kwargs["user"] == "app"
    assert environment._run.call_args.kwargs["cwd"] == "/opt/app/work/child"
    with environment.with_default_user("runner"):
        await environment.exec("id")
        assert environment._run.call_args.kwargs["user"] == "runner"
        await environment.exec("id", user=0)
        assert environment._run.call_args.kwargs["user"] == "root"
        await environment.exec("id", user="0")
        assert environment._run.call_args.kwargs["user"] == "root"
        await environment.exec("id", user="   ")
        assert environment._run.call_args.kwargs["user"] is None


async def test_numeric_uid_resolves_via_passwd_and_caches(running_environment):
    environment = running_environment
    environment._workdir = "/app"
    environment._run = AsyncMock(
        side_effect=[
            ExecResult(stdout="worker\n", return_code=0),
            ExecResult(stdout="uid=1000(worker)\n", return_code=0),
            ExecResult(stdout="uid=1000(worker)\n", return_code=0),
            ExecResult(stdout="", return_code=1),
        ]
    )

    await environment.exec("id", user=1000)
    await environment.exec("id", user="1000")
    # Lookup happens once, then two actual exec calls run as "worker".
    assert environment._run.call_count == 3
    assert '|| [ -n "$name" ]' in environment._run.call_args_list[0].args[0]
    assert environment._run.call_args_list[0].kwargs["user"] == "root"
    assert environment._run.call_args_list[1].kwargs["user"] == "worker"
    assert environment._run.call_args_list[2].kwargs["user"] == "worker"

    with pytest.raises(ValueError, match="numeric UID 10001"):
        await environment.exec("id", user=10001)

    with pytest.raises(ValueError, match="boolean"):
        await environment.exec("id", user=True)


async def test_envd_omits_basic_auth_to_preserve_oci_user(monkeypatch):
    def handle(request):
        assert "Authorization" not in request.headers
        assert request.headers["X-Access-Token"] == "instance-token"
        process = json.loads(request.content[5:])["process"]
        assert "cwd" not in process
        data = _frame({"event": {"end": {"exitCode": 0}}}) + _frame({}, 2)
        return httpx.Response(200, content=data)

    async with _mock_envd(monkeypatch, handle) as envd:
        result = await envd.run(
            "id", cwd=None, user=None, env=None, timeout=30, callback=None
        )
    assert result.return_code == 0


async def test_ags_envd_keepalive_and_server_timeout_grace(monkeypatch):
    seen_headers: list[httpx.Headers] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen_headers.append(request.headers)
        data = _frame({"event": {"end": {"exitCode": 0}}}) + _frame({}, 2)
        return httpx.Response(200, content=data)

    envd = AGSEnvdClient(
        "ap-guangzhou.tencentags.com",
        "test",
        AsyncMock(return_value="instance-token"),
        10,
    )
    await envd.aclose()
    monkeypatch.setattr(
        envd,
        "_client",
        httpx.AsyncClient(
            base_url="https://49983-test.ap-guangzhou.tencentags.com",
            transport=httpx.MockTransport(handle),
        ),
    )
    try:
        await envd.run("id", cwd=None, user=None, env=None, timeout=15, callback=None)
    finally:
        await envd.aclose()

    assert seen_headers[0]["Keepalive-Ping-Interval"] == "5"
    assert seen_headers[0]["Connect-Timeout-Ms"] == "45000"


async def test_ags_envd_deadline_exceeded_raises_timeout_and_aborts(monkeypatch):
    signalled = False

    def handle(request: httpx.Request) -> httpx.Response:
        nonlocal signalled
        if request.url.path == "/process.Process/Start":
            data = _frame({"event": {"start": {"pid": 9}}}) + _frame(
                {
                    "error": {
                        "code": "deadline_exceeded",
                        "message": "context deadline exceeded",
                    }
                },
                flags=2,
            )
            return httpx.Response(200, content=data)
        assert json.loads(request.content) == {
            "process": {"pid": 9},
            "signal": "SIGNAL_SIGKILL",
        }
        signalled = True
        return httpx.Response(200, json={})

    async with _mock_envd(monkeypatch, handle) as envd:
        with pytest.raises(TimeoutError, match="timed out"):
            await envd.run(
                "sleep 60", cwd=None, user="root", env=None, timeout=10, callback=None
            )
    assert signalled


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        ("signal: killed", 137),
        ("signal: terminated", 143),
        ("signal: segmentation fault (core dumped)", 139),
        ("signal: aborted (core dumped)", 134),
        ("signal: floating point exception (core dumped)", 136),
    ],
)
async def test_ags_envd_named_signal_exit_code(monkeypatch, status, expected):
    def handle(request: httpx.Request) -> httpx.Response:
        end = {"exitCode": -1, "exited": False, "status": status, "error": status}
        return httpx.Response(
            200, content=_frame({"event": {"end": end}}) + _frame({}, flags=2)
        )

    async with _mock_envd(monkeypatch, handle) as envd:
        result = await envd.run(
            "test", cwd=None, user="root", env=None, timeout=None, callback=None
        )
    assert result.return_code == expected


@pytest.mark.parametrize("user", [None, "root"])
@pytest.mark.parametrize("workdir", [None, "/configured/work"])
async def test_start_resolves_actual_workdir_with_user_override(
    running_environment, user, workdir
):
    environment = running_environment
    environment._sandbox_id = None
    environment._user = user
    environment._workdir = workdir
    environment._resolve_image = AsyncMock(return_value=None)
    environment._create_sandbox = AsyncMock()
    environment._run = AsyncMock(
        return_value=ExecResult(stdout=workdir or "/image/work", return_code=0)
    )
    environment.ensure_dirs = AsyncMock(return_value=None)
    environment._upload_environment_dir_after_start = AsyncMock()
    await environment.start(False)
    assert environment._run.call_args.kwargs["user"] == user
    assert environment._run.call_args.kwargs["cwd"] == workdir
    assert environment._run.call_args.kwargs["forward_output"] is False
    assert environment._workdir == (workdir or "/image/work")


async def test_create_sandbox_cancellation_handles_missing_instance(
    running_environment,
):
    environment = running_environment
    environment._sandbox_id = None
    release = asyncio.Event()
    started = asyncio.Event()

    async def fake_to_thread(*_args, **_kwargs):
        started.set()
        await release.wait()
        return Mock(Instance=None)

    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr("harbor_ags.environment.asyncio.to_thread", fake_to_thread)
    try:
        task = asyncio.create_task(environment._create_sandbox(None))
        await started.wait()
        task.cancel()
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert environment._sandbox_id is None
    finally:
        monkeypatch.undo()


async def test_upload_file_preserves_mode(running_environment, tmp_path):
    environment = running_environment
    environment._workdir = "/app"
    script = tmp_path / "run.sh"
    script.write_text("#!/bin/sh\necho ok\n")
    script.chmod(0o755)
    environment._envd = Mock(upload_file=AsyncMock())
    environment._run = AsyncMock(return_value=ExecResult(return_code=0))

    await environment.upload_file(script, "bin/run.sh")

    environment._envd.upload_file.assert_awaited_once_with(script, "/app/bin/run.sh")
    command = environment._run.call_args.args[0]
    assert command == "chmod 755 -- /app/bin/run.sh"
    assert environment._run.call_args.kwargs["user"] == "root"


async def test_upload_dir_uses_portable_tar_without_root_entry(
    running_environment, tmp_path
):
    import tarfile

    environment = running_environment
    environment._workdir = "/app"
    src = tmp_path / "src"
    src.mkdir()
    (src / "file.txt").write_text("hello")
    members: list[str] = []

    async def capture_upload(archive: Path, _remote: str) -> None:
        with tarfile.open(archive, "r:gz") as tf:
            members.extend(tf.getnames())

    environment._envd = Mock(upload_file=AsyncMock(side_effect=capture_upload))
    environment._run = AsyncMock(return_value=ExecResult(return_code=0))

    await environment.upload_dir(src, "/target")

    assert "." not in members
    assert members == ["file.txt"]
    unpack_cmd = environment._run.call_args_list[0].args[0]
    assert "tar -xzof " in unpack_cmd
    assert "--no-overwrite-dir" not in unpack_cmd
    assert "--no-same-owner" not in unpack_cmd


async def test_download_dir_tolerates_gnu_tar_file_changed_warning(
    running_environment, tmp_path
):
    import tarfile

    environment = running_environment
    environment._workdir = "/app"
    target = tmp_path / "out"

    async def fake_download(_remote: str, local: Path) -> None:
        with tarfile.open(local, "w:gz") as tf:
            sample = tmp_path / "sample.txt"
            sample.write_text("ok")
            tf.add(sample, arcname="sample.txt")

    environment._envd = Mock(download_file=AsyncMock(side_effect=fake_download))
    environment._run = AsyncMock(
        side_effect=[
            ExecResult(
                stderr="tar: ./live.log: file changed as we read it\n",
                return_code=1,
            ),
            ExecResult(return_code=0),
        ]
    )

    await environment.download_dir("/logs", target)
    assert (target / "sample.txt").read_text() == "ok"

    environment._run = AsyncMock(
        side_effect=[
            ExecResult(stderr="tar: /missing: Cannot open\n", return_code=1),
            ExecResult(return_code=0),
        ]
    )
    with pytest.raises(RuntimeError, match="Cannot open"):
        await environment.download_dir("/missing", target)


async def test_start_cancellation_cleans_up_created_sandbox(
    running_environment, monkeypatch
):
    environment = running_environment
    environment._sandbox_id = None
    release = asyncio.Event()
    started = asyncio.Event()
    stopped: list[bool] = []

    async def fake_to_thread(*_args, **_kwargs):
        started.set()
        await release.wait()
        return Mock(Instance=Mock(InstanceId="sbx-cancelled"))

    async def fake_stop(delete: bool) -> None:
        stopped.append(delete)
        environment._sandbox_id = None

    monkeypatch.setattr("harbor_ags.environment.asyncio.to_thread", fake_to_thread)
    environment._resolve_image = AsyncMock(return_value=None)
    environment.stop = fake_stop

    task = asyncio.create_task(environment.start(False))
    await started.wait()
    task.cancel()
    release.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert stopped == [True]


async def test_ags_image_build_invalid_metadata_raises_sandbox_build_failed(
    monkeypatch, tmp_path
):
    dockerfile = tmp_path / "Dockerfile"
    dockerfile.write_text("FROM ubuntu:24.04\n")

    async def docker(*args: str, check: bool = True) -> bool:
        Path(args[args.index("--metadata-file") + 1]).write_text("{}")
        return True

    monkeypatch.setattr("harbor_ags.image._docker", docker)
    with pytest.raises(SandboxBuildFailedError, match="containerimage.digest"):
        await build_image(
            context=tmp_path,
            dockerfile=dockerfile,
            tag="registry.example.com/team/image:harbor-test",
            force_build=True,
        )


def test_ags_options_schema_documents_all_fields():
    schema = AGSEnvironment.options_schema()
    properties = schema["properties"]
    for field_name in (
        "tool",
        "registry_repository",
        "image_registry_type",
        "envd_image",
        "envd_image_registry_type",
        "user",
        "sandbox_timeout_sec",
        "request_timeout_sec",
    ):
        assert properties[field_name].get("description"), field_name


@pytest.mark.parametrize("bad_user", ["root:staff", "0:0", "1000:1000", True, -1])
def test_ags_options_and_exec_reject_invalid_or_group_users(
    running_environment, bad_user
):
    with pytest.raises(ValueError):
        AGSOptions(user=bad_user)

    with pytest.raises(ValueError):
        asyncio.run(running_environment.exec("id", user=bad_user))


def test_ags_options_user_normalization():
    assert AGSOptions(user="   ").user is None
    assert AGSOptions(user=" worker ").user == "worker"
    assert AGSOptions(user=0).user == 0


@pytest.mark.parametrize("compose_name", ["docker-compose.yaml", "compose.yml"])
def test_validate_definition_rejects_compose_and_host_mounts(
    monkeypatch, tmp_path, compose_name
):
    for key, value in {
        "TENCENTCLOUD_SECRET_ID": "test-id",
        "TENCENTCLOUD_SECRET_KEY": "test-key",
        "AGS_REGION": "ap-guangzhou",
        "AGS_TOOL": "sdt-example",
    }.items():
        monkeypatch.setenv(key, value)
    monkeypatch.delenv("AGS_REGISTRY_REPOSITORY", raising=False)

    env_dir = tmp_path / f"env-{compose_name}"
    env_dir.mkdir()
    (env_dir / compose_name).write_text("services:\n  main:\n    image: ubuntu\n")
    with pytest.raises(ValueError, match="single-container"):
        EnvironmentFactory.create_environment_from_import_path(
            "harbor_ags.environment:AGSEnvironment",
            environment_dir=env_dir,
            environment_name="test",
            session_id="test__compose",
            trial_paths=TrialPaths(trial_dir=tmp_path),
            task_env_config=EnvironmentConfig(),
        )

    clean_dir = tmp_path / f"clean-{compose_name}"
    clean_dir.mkdir()
    with pytest.raises(ValueError, match="host mounts"):
        EnvironmentFactory.create_environment_from_import_path(
            "harbor_ags.environment:AGSEnvironment",
            environment_dir=clean_dir,
            environment_name="test",
            session_id="test__mounts",
            trial_paths=TrialPaths(trial_dir=tmp_path),
            task_env_config=EnvironmentConfig(),
            mounts=[{"type": "bind", "source": str(tmp_path), "target": "/mnt"}],
        )


async def test_get_access_token_caches_refreshes_serializes_and_validates(
    running_environment, monkeypatch
):
    from datetime import datetime, timedelta, timezone

    environment = running_environment
    environment._access_token = ""
    environment._token_expires_at = 0.0

    now = datetime.now(timezone.utc)
    future = (now + timedelta(minutes=10)).isoformat()
    expiring = (now + timedelta(seconds=10)).isoformat()
    calls = 0

    def acquire(_request):
        nonlocal calls
        calls += 1
        if calls == 1:
            return Mock(Token="tok-1", ExpiresAt=expiring)
        return Mock(Token=f"tok-{calls}", ExpiresAt=future)

    environment._ags.AcquireSandboxInstanceToken.side_effect = acquire

    # First call returns a token expiring in 10s (<30s buffer), so next call refreshes.
    assert await environment._get_access_token() == "tok-1"
    assert await environment._get_access_token() == "tok-2"
    # Second token has 10m left, so subsequent calls reuse cache.
    assert await environment._get_access_token() == "tok-2"
    assert calls == 2

    # Concurrent refreshes serialize behind _token_lock so only one SDK call runs.
    environment._access_token = ""
    environment._token_expires_at = 0.0
    release = asyncio.Event()
    entered = asyncio.Event()
    concurrent_calls = 0

    async def slow_to_thread(fn, req):
        nonlocal concurrent_calls
        concurrent_calls += 1
        entered.set()
        await release.wait()
        return fn(req)

    monkeypatch.setattr("harbor_ags.environment.asyncio.to_thread", slow_to_thread)
    t1 = asyncio.create_task(environment._get_access_token())
    await entered.wait()
    t2 = asyncio.create_task(environment._get_access_token())
    await asyncio.sleep(0)
    release.set()
    tok_a, tok_b = await asyncio.gather(t1, t2)
    assert tok_a == tok_b == "tok-3"
    assert concurrent_calls == 1

    # Missing Token or ExpiresAt fails loudly.
    monkeypatch.undo()
    environment._access_token = ""
    environment._token_expires_at = 0.0
    environment._ags.AcquireSandboxInstanceToken.side_effect = [
        Mock(Token="", ExpiresAt=future),
        Mock(Token="tok-no-exp", ExpiresAt=""),
    ]
    with pytest.raises(RuntimeError, match="access token"):
        await environment._get_access_token()
    with pytest.raises(RuntimeError, match="token expiration"):
        await environment._get_access_token()


async def test_build_image_reuses_cache_and_serializes_concurrent_builds(
    monkeypatch, tmp_path
):
    dockerfile = tmp_path / "Dockerfile"
    dockerfile.write_text("FROM ubuntu:24.04\n")
    tag = "registry.example.com/team/image:harbor-concurrent"
    digest = "sha256:" + "b" * 64
    pushed: set[str] = set()
    builds = 0
    started = asyncio.Event()
    release = asyncio.Event()

    async def fake_docker(*args: str, check: bool = True) -> bool:
        nonlocal builds
        if args[:2] == ("imagetools", "inspect"):
            return args[2] in pushed
        assert args[0] == "build"
        builds += 1
        started.set()
        await release.wait()
        Path(args[args.index("--metadata-file") + 1]).write_text(
            json.dumps({"containerimage.digest": digest})
        )
        pushed.add(tag)
        return True

    monkeypatch.setattr("harbor_ags.image._docker", fake_docker)
    first = asyncio.create_task(
        build_image(context=tmp_path, dockerfile=dockerfile, tag=tag, force_build=False)
    )
    await started.wait()
    second = asyncio.create_task(
        build_image(context=tmp_path, dockerfile=dockerfile, tag=tag, force_build=False)
    )
    await asyncio.sleep(0)
    release.set()
    res1, res2 = await asyncio.gather(first, second)
    assert builds == 1
    assert res1 == f"{tag}@{digest}"
    assert res2 == tag


async def test_docker_helper_handles_missing_binary_failure_and_cancellation(
    monkeypatch,
):
    async def missing_exec(*_args, **_kwargs):
        raise FileNotFoundError("docker")

    monkeypatch.setattr("harbor_ags.image.asyncio.create_subprocess_exec", missing_exec)
    with pytest.raises(SandboxBuildFailedError, match="Docker with Buildx"):
        await _docker("version")

    failing_proc = Mock(returncode=1, wait=AsyncMock(return_value=1))
    monkeypatch.setattr(
        "harbor_ags.image.asyncio.create_subprocess_exec",
        AsyncMock(return_value=failing_proc),
    )
    assert await _docker("imagetools", "inspect", "img:v1", check=False) is False
    with pytest.raises(SandboxBuildFailedError, match="exited with status 1"):
        await _docker("build", ".")

    killed = False
    entered = asyncio.Event()
    release = asyncio.Event()

    class HangingProc:
        returncode = None

        def kill(self) -> None:
            nonlocal killed
            killed = True
            self.returncode = -9
            release.set()

        async def wait(self) -> int:
            entered.set()
            await release.wait()
            return self.returncode or 0

    proc = HangingProc()
    monkeypatch.setattr(
        "harbor_ags.image.asyncio.create_subprocess_exec",
        AsyncMock(return_value=proc),
    )
    task = asyncio.create_task(_docker("build", "."))
    await entered.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert killed is True
