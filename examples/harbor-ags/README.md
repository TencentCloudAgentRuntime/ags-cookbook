# Harbor AGS provider

Run Harbor tasks on Tencent Cloud Agent Sandbox (AGS) through an independent
Python provider. The control plane uses the Tencent Cloud Python SDK; command
execution and file transfer use envd HTTP/Connect endpoints. envd is mounted as
a separate read-only Image Volume; it is not copied into task images. This
provider does not use the E2B SDK.

Harbor is pinned to official commit
`a215bfa03ccc026d22a0f11d5d6c51a8a46f0510`. It is installed as a dependency;
no Harbor fork or registry patch is required.

## Prerequisites

- Python >= 3.12, Git, and uv (>= 0.11).
- Tencent Cloud credentials permitted to start, acquire tokens for, and stop
  AGS instances; an existing Linux custom tool in the selected region.
- For Dockerfile tasks: Docker with Buildx, Linux AMD64 build support, a writable
  container registry, and AGS permission/network access to pull from it.
- The tool needs outbound access to any dependencies used by the task verifier.
- A published Linux AMD64 envd `0.5.14-oci` Image Volume containing
  `/usr/bin/envd`, owned by `0:0` with mode `4755`. See preparation below.
- The Tool must have a `RoleArn` that permits reading the volume registry.
  Both the task image and the volume must be reachable from AGS.
- Task images (including the Tool default image used for smoke tests) need Bash
  and tar, but do not need envd installed.

See Tencent Cloud's [custom image guide](https://cloud.tencent.com/document/product/1814/127487)
and [Image Volume documentation](https://cloud.tencent.com/document/product/1814/141335).

## Prepare the envd Image Volume

Build and publish the shared volume once using the cookbook recipe before
running `make run`. Run this from the repository root after setting
`AGS_ENVD_IMAGE` to your own registry reference with a version tag and
authenticating with `docker login`:

```bash
docker buildx build --platform linux/amd64 --provenance=false --sbom=false \
  --build-arg ENVD_BUILD_REVISION="$(git rev-parse HEAD)" \
  -f examples/envd-oci-env/Dockerfile.envd-volume \
  -t "$AGS_ENVD_IMAGE" --push .
```

Use the `0.5.14-oci` recipe, not an arbitrary stock envd image. Its static binary
supports the main image's OCI user, working directory, and environment defaults.
The setuid bit allows envd to execute commands as an explicitly requested user,
including root for Harbor file transfer and output-directory setup. The runtime
must permit setuid (`NoNewPrivs=0`, no `nosuid` mount flag).

Each start request adds a read-only `StorageMounts.Image` named `harbor-envd` at
`/opt/harbor-envd`, then starts `/opt/harbor-envd/usr/bin/envd -port 49983`.
The Tool must leave this mount name/path available. Its main image is preserved,
but its startup command is replaced by envd; the original entrypoint is not run.
The mounted image contributes files only, not its own OCI configuration.
Changing the volume does not invalidate the task image build cache.
Pin the volume using an immutable tag or a supported `tag@sha256:...` reference.
AGS can prepare the volume on first use; prewarming it avoids that startup delay.

Command user precedence is: explicit `exec(user=...)`, Harbor's phase default,
`--ek user=...`, then the main image's OCI user. The task's `workdir` overrides
the actual image working directory; relative execution/transfer paths resolve
against that directory. No `USER root` or envd layer is appended to task images.

## Setup

After publishing the envd Image Volume above, install dependencies, configure
`.env` (including `AGS_ENVD_IMAGE`), and run the smoke task:

```bash
cd examples/harbor-ags
make setup
cp .env.example .env
# Edit .env with your credentials, tool, and AGS_ENVD_IMAGE, then export it:
set -a
. ./.env
set +a
make run
```

`.env` is ignored by Git and is not loaded automatically. Use shell-compatible
quoting for values. `make run` executes the included smoke task with Harbor's
Oracle agent. No model API key is needed. Expected reward: `1.0`; results and
verifier logs are written under `.local/jobs/`. Harbor stops the sandbox during
normal trial cleanup; its timeout is also a lifetime limit.

## Dockerfile builds and Terminal-Bench

Set `AGS_REGISTRY_REPOSITORY` to a repository without a tag, and authenticate
Docker to that registry (`docker login <registry>`). The provider builds for
`linux/amd64` from the original Dockerfile, pushes the image, and passes its
digest to AGS. Dockerfile-specific ignore rules are preserved.
Without `--force-build`, an existing image with the task's generated cache tag
is reused by tag. Tasks with `docker_image` use that image directly, even when
a build repository is configured; no wrapper is built and Docker is unnecessary
for those runs. When a task has both `docker_image` and a Dockerfile,
`--force-build` rebuilds from the Dockerfile (requiring a build repository);
tasks without a Dockerfile continue to use their `docker_image` or Tool default
image even with `--force-build`.
For CCR personal edition, use a repository in the same region as the AGS tool;
a cross-region lookup can report `ResourceNotFound.Image` even when Docker can
pull that image. Private images also require the tool's image-pull authorization.

```bash
make run TASK=/path/to/harbor-task
# For TCR enterprise edition:
make run TASK=/path/to/harbor-task REGISTRY_TYPE=enterprise ENVD_REGISTRY_TYPE=enterprise

# Download a pinned real Terminal-Bench task and force a fresh Dockerfile build:
make terminal-bench
# Or: make terminal-bench REGISTRY_TYPE=enterprise ENVD_REGISTRY_TYPE=enterprise
```

`make terminal-bench` downloads `db-wal-recovery` from a fixed Terminal-Bench 2
revision into `.local/`, clears the task's prebuilt-image reference in a local
copy, and adds collection of `/app/recovered.json`. The Dockerfile, instruction,
Oracle solution, and verifier are unchanged. It runs Oracle, checks reward
`1.0`, and checks that the recovered JSON artifact contains 11 records. This is
an infrastructure validation, not a model benchmark score. Run logs, task
provenance, results, and artifacts remain under `.local/terminal-bench/`.

The run creates billable AGS instances and pushes images to your registry.
Completed instances are stopped; pushed images remain until you remove them.
Downloaded tasks, images, credentials, virtual environments, and run outputs
must not be committed to this repository.

## Use from Harbor

Install this package and Harbor into the same Python environment. Select the
provider by import path, not the built-in name `ags`:

```bash
uv run --locked harbor run -p tasks/ags-smoke -a oracle \
  -e harbor_ags.environment:AGSEnvironment \
  --ek sandbox_timeout_sec=1200 --jobs-dir .local/jobs
```

For job configuration, use
`environment.import_path = "harbor_ags.environment:AGSEnvironment"`.
The provider validates options and credentials in preflight. SDK credentials
remain in the host process; do not put them in task environment variables.

| Setting | Description |
| --- | --- |
| `TENCENTCLOUD_SECRET_ID`, `TENCENTCLOUD_SECRET_KEY` | Required Cloud API credentials |
| `TENCENTCLOUD_SESSION_TOKEN` | Optional temporary credential token (`TENCENTCLOUD_TOKEN` also accepted) |
| `AGS_REGION` | Required tool region |
| `AGS_TOOL` / `--ek tool=...` | Custom tool name or `sdt-...` ID for Linux tasks |
| `AGS_WINDOWS_TOOL` / `--ek windows_tool=...` | WAA (Windows Server desktop) tool name or `sdt-...` ID for `[environment].os = "windows"` tasks |
| `AGS_REGISTRY_REPOSITORY` / `--ek registry_repository=...` | Registry repository for builds |
| `AGS_ENVD_IMAGE` / `--ek envd_image=...` | Required envd Image Volume reference with tag or digest |
| `--ek envd_image_registry_type=...` | Volume registry: `personal` (default) or `enterprise` |
| `AGS_DOMAIN` | envd hostname suffix; defaults to `<region>.tencentags.com` |
| `AGS_ENDPOINT` | Cloud API hostname; defaults to `ags.tencentcloudapi.com` |
| `--ek image_registry_type=...` | `personal` (default), `enterprise`, or `custom` |
| `--ek user=...` | Optional command user override (username or numeric UID present in `/etc/passwd`); otherwise inherit the image user |
| `--ek sandbox_timeout_sec=...` | Instance lifetime, default 3600, range 300–86400 seconds |
| `--ek request_timeout_sec=...` | API and envd idle timeout, default 120 seconds, minimum 2 seconds |

## Windows tasks (WAA tool)

Tasks with `[environment].os = "windows"` run on an AGS WAA tool (ToolType
`waa`): a Windows Server 2025 desktop with the WAA control service on port
5000. No envd Image Volume, Dockerfile, registry, or Microsoft Benchmark Runner
is involved; the provider binds the existing WAA tool and uses its native
instance lifecycle, access tokens, and cleanup.

```toml
[environment]
os = "windows"
workdir = "C:\\app"          # optional; defaults to the desktop path
build_timeout_sec = 600.0

[environment.env]
TASK_VAR = "value"
```

```bash
AGS_WINDOWS_TOOL=<waa tool name or sdt-... ID> \
harbor run -p tasks/windows-waa-smoke -a oracle \
  -e harbor_ags.environment:AGSEnvironment
```

- Solution and verifier scripts use the Windows conventions (`solution/solve.bat`,
  `tests/test.bat`); `workdir` defaults to the interactive desktop
  (`C:\Users\<user>\Desktop`). Files under `environment/` are uploaded to the
  workdir after startup.
- Commands run as the logged-in desktop user (`user` overrides are ignored with
  a warning). The runner is installed at `C:\ProgramData\harbor-exec\runner.ps1`
  and executes each command through `cmd.exe /d /s /c "chcp 65001 >nul & ..."`
  with the requested cwd and environment variables. Output is collected after
  completion (no live streaming). Timeouts and cancellation terminate the whole
  process tree with `taskkill /T /F` and report exit code 124 on timeout.
- stdout/stderr are decoded as UTF-8 after `chcp 65001`; PowerShell and native
  UTF-8 programs print Chinese correctly. cmd built-ins such as `echo` still use
  the console code page, so write non-ASCII text from PowerShell or files.
- File transfers: single files use the WAA upload/download endpoints; directory
  transfers zip locally or in the sandbox so Unicode and space containing paths
  survive. Uploads create missing parent directories. Archives that would
  escape the target directory are rejected.
- Desktop automation: take screenshots with the WAA `/screenshot` endpoint
  (used at startup as a readiness check) or with .NET `CopyFromScreen`; drive
  Notepad/other GUI apps with `Start-Process`, `AppActivate`, `Set-Clipboard`,
  and `SendKeys` from a PowerShell script (run the `.ps1` from a `.bat` file
  with a UTF-8 BOM so Windows PowerShell 5.1 reads Chinese text correctly).
- Not supported and rejected before any cloud call: `docker_image`,
  `environment/Dockerfile`, Compose files, host mounts, `cpus`/`memory_mb`/
  `storage_mb` overrides and `ResourceMode.REQUEST` (the WAA tool owns fixed
  resources), `network_mode = "no-network"` and `"allowlist"` (the WAA tool
  controls network access), and SSH. `envd_image` and registry options are
  ignored with a warning so shared configs keep working.
- The WAA `/setup/execute` endpoint caps synchronous PowerShell commands at
  120 seconds; the provider only uses it for short setup calls and runs task
  commands through the runner instead.

## Scope and troubleshooting

- Supports single-container Linux AMD64 tasks, command output/exit status,
  file transfers, and tar-based directory transfers. Upload supports raw bytes
  and the older envd multipart format.
- Docker Compose, host mounts, SSH stream mode, and Harbor phase-specific
  network enforcement are unsupported. Configure network access on the AGS tool.
- Missing credentials or invalid options fail before trial execution.
- Image build/push failures: check Docker Buildx, AMD64 support, registry login,
  repository permissions, and access to the envd/base images.
- Instance startup failures: check tool region, registry type, image-pull
  permissions, the volume reference, Tool RoleArn, and the envd health endpoint
  on port 49983. Verify volume binary ownership/mode for non-root images.
- `FailedOperation.DependencyUnavailable` during image resolution can indicate
  that AGS cannot reach the registry. Successful push access from your laptop
  does not establish pull access from AGS.
- CCR personal edition accepts tags or `tag@sha256:...` references, not bare
  `repository@sha256:...` references. The builder preserves the tag with the digest.
- Resource overrides: AGS requires both `CPU` and `Memory` whenever
  `CustomConfiguration.Resources` is sent. If a task or `ResourceMode.IGNORE`
  leaves either unset, partial overrides fall back to the Tool default resources
  (or raise `ValueError` when the other resource explicitly requests
  `ResourceMode.REQUEST`).
- Verifier download timeouts: check sandbox egress to GitHub/PyPI.
- A task with `docker_image` normally uses that image; `--force-build` forces
  Dockerfile rebuilding when a Dockerfile and build repository are available.
- `--no-delete` leaves the sandbox running until its configured timeout.

## Tests and packaging

```bash
make test    # No cloud credentials required; HTTP and SDK calls are mocked
make check   # Ruff lint/format and ty type checks
make build   # Source distribution and wheel in dist/
```

When changing the Harbor pin, regenerate `uv.lock` and rerun these checks plus
a real task run. The provider uses Harbor interfaces that may change between
releases. Unit tests cover external loading/preflight, SDK request construction,
process streaming/cancellation/timeouts, file and directory transfers,
unmodified Dockerfile builds, prebuilt-image reuse, Image Volume requests,
OCI user and numeric UID handling, and idempotent sandbox cleanup/retry.

## License

Apache-2.0; see [LICENSE](LICENSE) and
[third-party notices](THIRD_PARTY_NOTICES.md). Keep upstream copyright and
attribution notices when redistributing modified source or bundled dependencies.
Container images and downloaded benchmark content have their own applicable
license obligations.
