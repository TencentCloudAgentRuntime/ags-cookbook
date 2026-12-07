"""Build and run a pinned Terminal-Bench task, then verify collected artifacts."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import tomllib
from datetime import datetime, timezone
from pathlib import Path

UPSTREAM = "https://github.com/laude-institute/terminal-bench-2.git"
REVISION = "2fd12b88aafdd04a52c298e3940bcb189f9766d6"
TASK = "db-wal-recovery"
ROOT = Path(__file__).resolve().parents[1]


def run(*args: str, cwd: Path | None = None) -> None:
    subprocess.run(args, cwd=cwd, check=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--registry-type",
        choices=["personal", "enterprise", "custom"],
        default="personal",
    )
    parser.add_argument(
        "--envd-registry-type", choices=["personal", "enterprise"], default="personal"
    )
    args = parser.parse_args()
    # Validate before downloading or allocating resources.
    from harbor_ags.environment import AGSEnvironment

    AGSEnvironment.preflight(
        {
            "image_registry_type": args.registry_type,
            "envd_image_registry_type": args.envd_registry_type,
        }
    )
    import os

    if not os.environ.get("AGS_REGISTRY_REPOSITORY", "").strip():
        parser.error("AGS_REGISTRY_REPOSITORY is required for a real Dockerfile build")
    if not os.environ.get("AGS_TOOL", "").strip():
        parser.error("AGS_TOOL is required")
    run("docker", "buildx", "version")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
    output = ROOT / ".local" / "terminal-bench" / stamp
    upstream = output / "upstream"
    upstream.mkdir(parents=True)
    run("git", "init", "--quiet", str(upstream))
    run("git", "remote", "add", "origin", UPSTREAM, cwd=upstream)
    run("git", "sparse-checkout", "set", TASK, cwd=upstream)
    run("git", "fetch", "--depth=1", "origin", REVISION, cwd=upstream)
    run("git", "checkout", "--detach", "FETCH_HEAD", cwd=upstream)
    task = output / "task" / TASK
    shutil.copytree(upstream / TASK, task)
    config = task / "task.toml"
    original = config.read_text()
    # This pinned task has a prebuilt image. Remove it so the original Dockerfile
    # is used, and ask Harbor to retrieve the task's result as an artifact.
    if "artifacts = []" not in original:
        raise RuntimeError("Unexpected upstream task artifact configuration")
    updated = original.replace(
        "artifacts = []", 'artifacts = ["/app/recovered.json"]', 1
    )
    updated = (
        "\n".join(
            line
            for line in updated.splitlines()
            if not line.startswith("docker_image = ")
        )
        + "\n"
    )
    if "docker_image" in tomllib.loads(updated)["environment"]:
        raise RuntimeError("The task still references a prebuilt image")
    config.write_text(updated)
    provenance = {
        "repository": UPSTREAM,
        "revision": REVISION,
        "task": TASK,
        "task_toml_original_sha256": hashlib.sha256(original.encode()).hexdigest(),
        "changes": ["remove prebuilt docker_image", "collect /app/recovered.json"],
        "unchanged_files_sha256": {
            str(p.relative_to(task)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(task.rglob("*"))
            if p.is_file() and p != config
        },
    }
    (output / "provenance.json").write_text(json.dumps(provenance, indent=2) + "\n")
    print(f"Building and running {TASK}; results: {output}", flush=True)
    command = [
        sys.executable,
        "-m",
        "harbor.cli.main",
        "run",
        "-p",
        str(task),
        "-a",
        "oracle",
        "-e",
        "harbor_ags.environment:AGSEnvironment",
        "--force-build",
        "--jobs-dir",
        str(output / "jobs"),
        "--ek",
        f"image_registry_type={args.registry_type}",
        "--ek",
        "sandbox_timeout_sec=1800",
        "--ek",
        f"envd_image_registry_type={args.envd_registry_type}",
    ]
    # Keep complete build/verifier output locally rather than checking it into Git.
    with (output / "run.log").open("w") as log:
        result = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT)
    trials = list((output / "jobs").glob("*/*/result.json"))
    if result.returncode or len(trials) != 1:
        raise RuntimeError(f"Harbor failed; inspect {output / 'run.log'}")
    trial = json.loads(trials[0].read_text())
    rewards = (trial.get("verifier_result") or {}).get("rewards") or {}
    if trial.get("exception_info") or rewards.get("reward") != 1.0:
        raise RuntimeError(f"Task failed; inspect {trials[0]}")
    artifact = trials[0].parent / "artifacts" / "app" / "recovered.json"
    records = json.loads(artifact.read_text())
    if not isinstance(records, list) or len(records) != 11:
        raise RuntimeError(f"Unexpected recovered records in {artifact}")
    summary = {
        "envd_image": os.environ["AGS_ENVD_IMAGE"],
        "envd_delivery": "image_volume",
        "reward": 1.0,
        "recovered_records": len(records),
        "trial": str(trials[0]),
    }
    (output / "validation.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
