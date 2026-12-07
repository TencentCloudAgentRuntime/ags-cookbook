# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Tencent.
# Adapted from the Harbor AGS integration; moved to an external provider package.
from __future__ import annotations

import asyncio
import json
import os
import posixpath
import re
import shlex
import stat
import tempfile
import time
from contextlib import asynccontextmanager
from datetime import datetime
from hashlib import sha256
from math import ceil
from pathlib import Path
from typing import Any, Literal, NamedTuple, cast, override
from uuid import uuid4

from harbor.environments.base import BaseEnvironment, ExecResult
from harbor.environments.capabilities import (
    EnvironmentCapabilities,
    EnvironmentResourceCapabilities,
)
from harbor.environments.definition import should_use_prebuilt_docker_image
from harbor.environments.options import EnvironmentOptions
from harbor.environments.tar_transfer import (
    extract_dir_from_file,
    pack_dir_to_file,
    tar_pack_succeeded,
)
from harbor.models.trial.config import ResourceMode
from pydantic import Field, field_validator
from tencentcloud.ags.v20250920 import ags_client, models
from tencentcloud.common.credential import Credential
from tencentcloud.common.exception.tencent_cloud_sdk_exception import (
    TencentCloudSDKException,
)
from tencentcloud.common.profile.client_profile import ClientProfile
from tencentcloud.common.profile.http_profile import HttpProfile

from harbor_ags.envd import ENVD_PORT, TRANSFER_TIMEOUT_SEC, AGSEnvdClient
from harbor_ags.image import build_image

ENVD_MOUNT_PATH = "/opt/harbor-envd"
ENVD_COMMAND = f"{ENVD_MOUNT_PATH}/usr/bin/envd"
IMAGE_REFERENCE = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._:/@-]*")

DOMAIN = re.compile(r"[a-zA-Z0-9](?:[a-zA-Z0-9.-]*[a-zA-Z0-9])?")
REPOSITORY = re.compile(r"[a-z0-9.-]+(?::[0-9]+)?(?:/[a-z0-9._-]+)+")
_TERMINAL_INSTANCE_STATE = re.compile(
    r"\b(?:in\s+(?:stopped|terminated|deleted)\s+state|"
    r"already\s+(?:stopped|terminated|deleted)|"
    r"(?:stopped|terminated|deleted)\s+sandbox\s+instances?\s+cannot\s+be\s+stopped)\b",
    re.IGNORECASE,
)
COMPOSE_FILES = (
    "docker-compose.yaml",
    "docker-compose.yml",
    "compose.yaml",
    "compose.yml",
)


class AGSOptions(EnvironmentOptions):
    """User-facing kwargs for Tencent Cloud Agent Runtime sandboxes."""

    tool: str | None = Field(
        default=None,
        description="AGS custom tool name or sdt-... ID (defaults to AGS_TOOL).",
    )
    registry_repository: str | None = Field(
        default=None,
        description="Container registry/repository without a tag for Dockerfile builds (defaults to AGS_REGISTRY_REPOSITORY).",
    )
    image_registry_type: Literal["personal", "enterprise", "custom"] = Field(
        default="personal",
        description="Registry type for the task image: personal, enterprise, or custom.",
    )
    envd_image: str | None = Field(
        default=None,
        description="Image reference with tag or digest for the read-only envd 0.5.14-oci Image Volume (defaults to AGS_ENVD_IMAGE).",
    )
    envd_image_registry_type: Literal["personal", "enterprise"] = Field(
        default="personal",
        description="Registry type for the envd Image Volume: personal or enterprise.",
    )
    user: str | int | None = Field(
        default=None,
        description="Optional command user override: username or numeric UID in /etc/passwd (defaults to the image OCI user; group specifiers like user:group are unsupported).",
    )
    sandbox_timeout_sec: int = Field(
        default=3600,
        ge=300,
        le=86400,
        description="Sandbox instance lifetime in seconds (range: 300-86400).",
    )
    request_timeout_sec: int = Field(
        default=120,
        ge=2,
        description="Cloud API and envd idle request timeout in seconds (minimum: 2).",
    )

    @field_validator("user", mode="before")
    @classmethod
    def _validate_user(cls, value: Any) -> Any:
        if isinstance(value, bool):
            raise ValueError("user must be a username or UID, not a boolean.")
        if isinstance(value, str):
            value = value.strip()
            if ":" in value:
                raise ValueError(
                    "AGS envd supports a username or numeric UID only; "
                    "group specifiers (user:group or uid:gid) are not supported."
                )
            return value or None
        if isinstance(value, int) and value < 0:
            raise ValueError("user UID must be non-negative.")
        return value


class _MissingCredentialError(ValueError):
    """Required AGS credential or region environment variable is unset."""


class _ResolvedConfig(NamedTuple):
    secret_id: str
    secret_key: str
    session_token: str | None
    region: str
    domain: str
    endpoint: str
    tool: str
    repository: str | None
    envd_image: str


class AGSEnvironment(BaseEnvironment):
    options_model = AGSOptions

    @staticmethod
    @override
    def type() -> str:
        return "ags"

    @property
    @override
    def capabilities(self) -> EnvironmentCapabilities:
        return EnvironmentCapabilities()

    @classmethod
    @override
    def resource_capabilities(cls) -> EnvironmentResourceCapabilities:
        return EnvironmentResourceCapabilities(
            cpu_request=True, memory_request=True, fractional_cpus=True
        )

    @classmethod
    def _resolve_config(cls, options: AGSOptions) -> _ResolvedConfig:
        creds: dict[str, str] = {}
        for name in ("TENCENTCLOUD_SECRET_ID", "TENCENTCLOUD_SECRET_KEY", "AGS_REGION"):
            value = os.environ.get(name, "").strip()
            if not value:
                raise _MissingCredentialError(f"Set {name} to use the AGS environment.")
            creds[name] = value
        envd_image = cls._envd_image_reference(options)
        region = creds["AGS_REGION"]
        domain = os.environ.get("AGS_DOMAIN", "").strip() or f"{region}.tencentags.com"
        endpoint = (
            os.environ.get("AGS_ENDPOINT", "").strip() or "ags.tencentcloudapi.com"
        )
        if not DOMAIN.fullmatch(domain) or not DOMAIN.fullmatch(endpoint):
            raise ValueError(
                "AGS_DOMAIN and AGS_ENDPOINT must be hostnames without https://."
            )
        tool = (options.tool or os.environ.get("AGS_TOOL", "")).strip()
        if not tool:
            raise ValueError("Set AGS_TOOL or pass the tool environment option.")
        repository = (
            options.registry_repository or os.environ.get("AGS_REGISTRY_REPOSITORY", "")
        ).strip() or None
        if repository and not REPOSITORY.fullmatch(repository):
            raise ValueError(
                "registry_repository must be a registry/repository without a tag."
            )
        session_token = (
            os.environ.get("TENCENTCLOUD_SESSION_TOKEN", "").strip()
            or os.environ.get("TENCENTCLOUD_TOKEN", "").strip()
            or None
        )
        return _ResolvedConfig(
            secret_id=creds["TENCENTCLOUD_SECRET_ID"],
            secret_key=creds["TENCENTCLOUD_SECRET_KEY"],
            session_token=session_token,
            region=region,
            domain=domain,
            endpoint=endpoint,
            tool=tool,
            repository=repository,
            envd_image=envd_image,
        )

    @classmethod
    @override
    def preflight(cls, kwargs: dict[str, Any] | None = None) -> None:
        super().preflight(kwargs)
        options = cast(AGSOptions, cls.parse_options(kwargs))
        try:
            cls._resolve_config(options)
        except _MissingCredentialError as exc:
            raise SystemExit(str(exc)) from None

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        options = cast(AGSOptions, self.options)
        config = self._resolve_config(options)
        self._validate_resource_pair()
        self._domain = config.domain
        self._tool = config.tool
        self._repository = config.repository
        if (
            self._dockerfile.is_file()
            and not self.task_env_config.docker_image
            and not self._repository
        ):
            raise ValueError(
                "Set AGS_REGISTRY_REPOSITORY to build and publish the task Dockerfile."
            )
        self._envd_image = config.envd_image
        self._envd_image_registry_type = options.envd_image_registry_type
        self._image_registry_type = options.image_registry_type
        self._user = options.user
        self._sandbox_timeout_sec = options.sandbox_timeout_sec
        self._request_timeout_sec = options.request_timeout_sec
        self._sandbox_id: str | None = None
        self._envd: AGSEnvdClient | None = None
        self._access_token = ""
        self._token_expires_at = 0.0
        self._token_lock = asyncio.Lock()
        self._uid_users: dict[int, str] = {}
        self._ags = ags_client.AgsClient(
            Credential(
                config.secret_id,
                config.secret_key,
                config.session_token,
            ),
            config.region,
            ClientProfile(
                httpProfile=HttpProfile(
                    endpoint=config.endpoint, reqTimeout=options.request_timeout_sec
                )
            ),
        )
        # envd 0.5.14-oci inherits the actual image WORKDIR, including FROM defaults.
        self._workdir = self.task_env_config.workdir

    @staticmethod
    def _envd_image_reference(options: AGSOptions) -> str:
        image = (options.envd_image or os.environ.get("AGS_ENVD_IMAGE", "")).strip()
        if not image:
            raise ValueError(
                "Set AGS_ENVD_IMAGE or pass envd_image for the envd Image Volume."
            )
        if not IMAGE_REFERENCE.fullmatch(image):
            raise ValueError(
                "envd_image must be an image reference with a tag or digest."
            )
        last = image.rsplit("/", 1)[-1]
        if "@" in last:
            name_part, digest = last.split("@", 1)
            valid_ref = bool(name_part) and ":" in digest and all(digest.split(":", 1))
        elif ":" in last:
            name_part, tag = last.split(":", 1)
            valid_ref = bool(name_part) and bool(tag)
        else:
            valid_ref = False
        if not valid_ref:
            raise ValueError(
                "envd_image must be an image reference with a tag or digest."
            )
        return image

    @property
    def _dockerfile(self) -> Path:
        return self.environment_dir / "Dockerfile"

    @override
    def _validate_definition(self) -> None:
        if any((self.environment_dir / name).is_file() for name in COMPOSE_FILES):
            raise ValueError("The AGS provider supports single-container Harbor tasks.")
        if self._host_mounts:
            raise ValueError("The AGS provider does not support host mounts.")

    async def _resolve_image(self, force_build: bool) -> str | None:
        image = self.task_env_config.docker_image
        if should_use_prebuilt_docker_image(
            self.environment_dir,
            docker_image=image,
            force_build=force_build,
        ):
            # A prebuilt task image is used unchanged, even with a build repository.
            return image
        if not self._dockerfile.is_file():
            if force_build:
                self.logger.warning("No task Dockerfile found; ignoring --force-build.")
            return image
        if not self._repository:
            raise ValueError(
                "Set AGS_REGISTRY_REPOSITORY to build the task Dockerfile."
            )
        # Keep this cache separate from the former envd-injected images.
        fingerprint = sha256(
            f"v2-image-volume\n{self.environment_id}".encode()
        ).hexdigest()[:32]
        # Forced builds get a fresh tag so concurrent trials cannot replace a tag
        # being resolved by a non-forced trial.
        tag = f"{self._repository}:harbor-{fingerprint}"
        if force_build:
            tag += f"-{uuid4().hex[:12]}"
        return await build_image(
            context=self.environment_dir,
            dockerfile=self._dockerfile,
            tag=tag,
            force_build=force_build,
        )

    def _validate_resource_pair(self) -> None:
        explicit_request = (
            self._cpu_resource_mode == ResourceMode.REQUEST
            or self._memory_resource_mode == ResourceMode.REQUEST
        )
        if explicit_request and (
            self._effective_cpus is None or self._effective_memory_mb is None
        ):
            raise ValueError(
                "AGS CustomConfiguration.Resources requires both cpus and memory_mb "
                "when requesting resource overrides."
            )

    def _resource_configuration(self) -> dict[str, str] | None:
        self._validate_resource_pair()
        cpus = self._effective_cpus
        memory_mb = self._effective_memory_mb
        storage_mb = self._effective_storage_mb
        if cpus is None and memory_mb is None and storage_mb is None:
            return None
        if cpus is None or memory_mb is None:
            self.logger.warning(
                "AGS CustomConfiguration.Resources requires both CPU and Memory; "
                "omitting partial resource overrides (cpus=%r, memory_mb=%r, "
                "storage_mb=%r) and falling back to the Tool default resources.",
                cpus,
                memory_mb,
                storage_mb,
            )
            return None
        resources: dict[str, str] = {
            "CPU": str(cpus),
            "Memory": f"{memory_mb}Mi",
        }
        if storage_mb is not None:
            storage_gib = ceil(storage_mb / 1024)
            if storage_gib > 20:
                self.logger.warning(
                    "Requested storage %dGi exceeds the documented AGS maximum of 20Gi.",
                    storage_gib,
                )
            size = next(
                (size for size in (1, 5, 10, 20) if size >= storage_gib), storage_gib
            )
            resources["Storage"] = f"{size}Gi"
        return resources

    def _start_request(self, image: str | None) -> models.StartSandboxInstanceRequest:
        params: dict[str, Any] = {
            "ToolId" if self._tool.startswith("sdt-") else "ToolName": self._tool,
            "Timeout": f"{self._sandbox_timeout_sec}s",
            "ClientToken": uuid4().hex,
            "AuthMode": "TOKEN",
            "Metadata": [{"Name": "harbor.session_id", "Value": self.session_id}],
        }
        params["StorageMounts"] = [
            {
                "Name": "harbor-envd",
                "MountPath": ENVD_MOUNT_PATH,
                "ReadOnly": True,
                "StorageSource": {
                    "Image": {
                        "Reference": self._envd_image,
                        "ImageRegistryType": self._envd_image_registry_type,
                    }
                },
            }
        ]
        configuration: dict[str, Any] = {
            "Command": [ENVD_COMMAND],
            "Args": ["-port", str(ENVD_PORT)],
            "Probe": {
                "HttpGet": {"Path": "/health", "Port": ENVD_PORT, "Scheme": "HTTP"},
                "ReadyTimeoutMs": 30000,
                "ProbePeriodMs": 3000,
                "ProbeTimeoutMs": 1000,
                "SuccessThreshold": 1,
                "FailureThreshold": 10,
            },
        }
        if image:
            configuration.update(
                Image=image, ImageRegistryType=self._image_registry_type
            )
        if env := self._startup_env():
            configuration["Env"] = [
                {"Name": name, "Value": value} for name, value in env.items()
            ]
        if resources := self._resource_configuration():
            configuration["Resources"] = resources
        if configuration:
            params["CustomConfiguration"] = configuration
        request = models.StartSandboxInstanceRequest()
        request.from_json_string(json.dumps(params))
        return request

    async def _create_sandbox(self, image: str | None) -> None:
        request = self._start_request(image)
        # The SDK call runs in a thread. Keep it alive on cancellation so
        # start() can still capture and stop any allocated instance.
        start = asyncio.create_task(
            asyncio.to_thread(self._ags.StartSandboxInstance, request)
        )
        try:
            response = await asyncio.shield(start)
        except asyncio.CancelledError:
            try:
                response = await start
            except Exception:
                pass
            else:
                if response.Instance is not None and response.Instance.InstanceId:
                    self._sandbox_id = response.Instance.InstanceId
            raise
        if response.Instance is None or not response.Instance.InstanceId:
            raise RuntimeError("AGS did not return a sandbox instance ID.")
        self._sandbox_id = response.Instance.InstanceId
        self._envd = AGSEnvdClient(
            self._domain,
            self._sandbox_id,
            self._get_access_token,
            self._request_timeout_sec,
        )

    async def _get_access_token(self) -> str:
        async with self._token_lock:
            if self._access_token and time.time() < self._token_expires_at - 30:
                return self._access_token
            request = models.AcquireSandboxInstanceTokenRequest()
            request.InstanceId = self._sandbox_id
            response = await asyncio.to_thread(
                self._ags.AcquireSandboxInstanceToken, request
            )
            if not response.Token:
                raise RuntimeError("AGS did not return an envd access token.")
            if not response.ExpiresAt:
                raise RuntimeError("AGS did not return an envd token expiration.")
            self._token_expires_at = datetime.fromisoformat(
                response.ExpiresAt
            ).timestamp()
            self._access_token = response.Token
            return self._access_token

    @override
    async def start(self, force_build: bool) -> None:
        if self._sandbox_id is not None:
            raise RuntimeError("This AGS environment already has a sandbox.")
        image = await self._resolve_image(force_build)
        try:
            await self._create_sandbox(image)
            self.logger.debug("Started AGS sandbox %s", self._sandbox_id)
            result = await self._run(
                "pwd",
                cwd=self._workdir,
                user=await self._resolve_exec_user(None),
                timeout=30,
                env=self._merge_env(None),
                forward_output=False,
            )
            if result.return_code or not result.stdout:
                raise RuntimeError(
                    f"Could not resolve the AGS workdir: {result.stderr}"
                )
            self._workdir = result.stdout.strip()
            created = await self.ensure_dirs(self._mount_targets(writable_only=True))
            if created and created.return_code:
                raise RuntimeError(
                    f"Could not create AGS output directories: {created.stderr}"
                )
            await self._upload_environment_dir_after_start()
        except BaseException:
            try:
                await self.stop(delete=True)
            except Exception:
                self.logger.exception(
                    "Could not clean up the partially started AGS sandbox."
                )
            raise

    @staticmethod
    def _is_already_stopped_error(exc: TencentCloudSDKException) -> bool:
        code = exc.get_code()
        if code in {"ResourceNotFound", "ResourceNotFound.SandboxInstance"}:
            return True
        if code == "UnsupportedOperation.SandboxInstance":
            return bool(_TERMINAL_INSTANCE_STATE.search(exc.get_message() or ""))
        return False

    @override
    async def stop(self, delete: bool) -> None:
        if self._sandbox_id is None:
            return
        if self._envd is not None:
            try:
                await self._envd.aclose()
            except Exception:
                # A local transport failure must not prevent cloud cleanup.
                self.logger.warning(
                    "Could not close the AGS envd client.", exc_info=True
                )
            finally:
                self._envd = None
        if delete:
            request = models.StopSandboxInstanceRequest()
            request.InstanceId = self._sandbox_id
            try:
                await asyncio.to_thread(self._ags.StopSandboxInstance, request)
            except TencentCloudSDKException as exc:
                if not self._is_already_stopped_error(exc):
                    raise
        else:
            self.logger.info(
                "AGS sandbox %s will be reclaimed at its configured timeout.",
                self._sandbox_id,
            )
        self._sandbox_id = None
        self._access_token = ""
        self._token_expires_at = 0
        self._uid_users.clear()

    @property
    def _running_sandbox(self) -> AGSEnvdClient:
        if self._envd is None:
            raise RuntimeError("Start the AGS environment before using its sandbox.")
        return self._envd

    async def _run(
        self,
        command: str,
        *,
        cwd: str | None,
        user: str | None,
        timeout: int | None,
        env: dict[str, str] | None = None,
        forward_output: bool = False,
    ) -> ExecResult:
        return await self._running_sandbox.run(
            command,
            cwd=cwd,
            user=user,
            env=env,
            timeout=timeout,
            callback=self._output_callback() if forward_output else None,
        )

    async def _resolve_exec_user(self, user: str | int | None) -> str | None:
        if user is None:
            user = self.default_user
        if user is None:
            user = self._user
        if user is None:
            return None
        if isinstance(user, bool):
            raise ValueError("user must be a username or UID, not a boolean.")
        if isinstance(user, str):
            user = user.strip()
            if not user:
                return None
            if ":" in user:
                raise ValueError(
                    "AGS envd supports a username or numeric UID only; "
                    "group specifiers (user:group or uid:gid) are not supported."
                )
            if not user.isdigit():
                return user
            uid = int(user)
        else:
            if user < 0:
                raise ValueError(f"Invalid numeric UID: {user}")
            uid = user
        if uid == 0:
            return "root"
        if uid in self._uid_users:
            return self._uid_users[uid]
        # envd BasicAuth looks up usernames via os/user.Lookup rather than UIDs.
        result = await self._run(
            'while IFS=: read -r name _ entry_uid _ || [ -n "$name" ]; do '
            f'[ "$entry_uid" = "{uid}" ] && printf \'%s\\n\' "$name" && exit 0; '
            "done < /etc/passwd; exit 1",
            cwd="/",
            user="root",
            timeout=30,
        )
        username = (result.stdout or "").strip() if result.return_code == 0 else ""
        if not username:
            raise ValueError(
                f"AGS envd requires a /etc/passwd username for numeric UID {uid}."
            )
        self._uid_users[uid] = username
        return username

    @override
    async def exec(
        self,
        command: str,
        cwd: str | None = None,
        env: dict[str, str] | None = None,
        timeout_sec: int | None = None,
        user: str | int | None = None,
    ) -> ExecResult:
        resolved_user = await self._resolve_exec_user(user)
        return await self._run(
            command,
            cwd=self._remote_path(cwd) if cwd else self._workdir,
            user=resolved_user,
            timeout=timeout_sec,
            env=self._merge_env(env),
            forward_output=True,
        )

    def _remote_path(self, path: str) -> str:
        return posixpath.join(self._workdir or "/", path)

    @override
    async def upload_file(self, source_path: Path | str, target_path: str) -> None:
        source = Path(source_path)
        remote = self._remote_path(target_path)
        await self._running_sandbox.upload_file(source, remote)
        mode = stat.S_IMODE(source.stat().st_mode)
        result = await self._run(
            f"chmod {mode:o} -- {shlex.quote(remote)}",
            cwd="/",
            user="root",
            timeout=30,
        )
        if result.return_code:
            detail = result.stderr or result.stdout or f"exit code {result.return_code}"
            raise RuntimeError(f"Could not set permissions on {remote}: {detail}")

    @override
    async def download_file(self, source_path: str, target_path: Path | str) -> None:
        await self._running_sandbox.download_file(
            self._remote_path(source_path), Path(target_path)
        )

    @asynccontextmanager
    async def _transfer_archive(self):
        path = f"/tmp/harbor-ags-{uuid4().hex}.tar.gz"
        try:
            yield path
        finally:
            try:
                result = await self._run(
                    f"rm -f {path}", cwd="/", user="root", timeout=30
                )
                if result.return_code:
                    self.logger.warning(
                        "Could not remove AGS transfer archive %s", path
                    )
            except Exception:
                self.logger.warning(
                    "Could not remove AGS transfer archive %s", path, exc_info=True
                )

    @override
    async def upload_dir(self, source_dir: Path | str, target_dir: str) -> None:
        target = shlex.quote(self._remote_path(target_dir))
        with tempfile.TemporaryDirectory() as temp:
            archive = Path(temp) / "transfer.tar.gz"
            await asyncio.to_thread(
                pack_dir_to_file, source_dir, archive, include_root=False
            )
            async with self._transfer_archive() as remote:
                await self._running_sandbox.upload_file(archive, remote)
                result = await self._run(
                    f"mkdir -p -- {target} && tar -xzof {remote} -C {target}",
                    cwd="/",
                    user="root",
                    timeout=TRANSFER_TIMEOUT_SEC,
                )
                if result.return_code:
                    detail = (
                        result.stderr
                        or result.stdout
                        or f"exit code {result.return_code}"
                    )
                    raise RuntimeError(f"Could not upload directory to AGS: {detail}")

    @override
    async def download_dir(self, source_dir: str, target_dir: Path | str) -> None:
        source = shlex.quote(self._remote_path(source_dir))
        with tempfile.TemporaryDirectory() as temp:
            archive = Path(temp) / "transfer.tar.gz"
            async with self._transfer_archive() as remote:
                result = await self._run(
                    f"tar -czf {remote} -C {source} .",
                    cwd="/",
                    user="root",
                    timeout=TRANSFER_TIMEOUT_SEC,
                )
                if not tar_pack_succeeded(
                    result.return_code,
                    stdout=result.stdout,
                    stderr=result.stderr,
                    logger=self.logger,
                ):
                    detail = (
                        result.stderr
                        or result.stdout
                        or f"exit code {result.return_code}"
                    )
                    raise RuntimeError(f"Could not archive AGS directory: {detail}")
                await self.download_file(remote, archive)
            await asyncio.to_thread(extract_dir_from_file, archive, target_dir)
