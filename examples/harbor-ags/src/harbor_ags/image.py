# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Tencent.
# Adapted from the Harbor AGS integration; moved to an external provider package.
import asyncio
import json
import tempfile
from pathlib import Path

from harbor.environments.base import SandboxBuildFailedError


async def _docker(*args: str, check: bool = True) -> bool:
    try:
        output = None if check else asyncio.subprocess.DEVNULL
        process = await asyncio.create_subprocess_exec(
            "docker", "buildx", *args, stdout=output, stderr=output
        )
    except FileNotFoundError as exc:
        raise SandboxBuildFailedError(
            "Docker with Buildx is required when AGS_REGISTRY_REPOSITORY is set."
        ) from exc

    try:
        status = await process.wait()
    except asyncio.CancelledError:
        if process.returncode is None:
            process.kill()
        await process.wait()
        raise
    if status and check:
        raise SandboxBuildFailedError(
            f"docker buildx {args[0]} exited with status {status}. "
            "See the build output for details."
        )
    return status == 0


async def build_image(
    *,
    context: Path,
    dockerfile: Path,
    tag: str,
    force_build: bool,
) -> str:
    """Build the original task Dockerfile without injecting runtime files."""
    if not force_build and await _docker("imagetools", "inspect", tag, check=False):
        return tag

    with tempfile.TemporaryDirectory(prefix="harbor-ags-build-") as temp_dir:
        temp = Path(temp_dir)
        metadata_file = temp / "metadata.json"
        await _docker(
            "build",
            "--platform=linux/amd64",
            "--provenance=false",
            "--sbom=false",
            "--push",
            "--tag",
            tag,
            "--file",
            str(dockerfile),
            "--metadata-file",
            str(metadata_file),
            *(("--pull", "--no-cache") if force_build else ()),
            str(context),
        )
        try:
            digest = json.loads(metadata_file.read_text())["containerimage.digest"]
        except (OSError, json.JSONDecodeError, KeyError, TypeError) as exc:
            raise SandboxBuildFailedError(
                "docker buildx build did not write a valid containerimage.digest."
            ) from exc
        if not isinstance(digest, str) or not digest:
            raise SandboxBuildFailedError(
                "docker buildx build returned an empty containerimage.digest."
            )
        return f"{tag}@{digest}"
