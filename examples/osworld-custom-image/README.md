# Customize an OSWorld Image on AGS

This example walks through two workflows on Agent Sandbox (AGS):

1. **Open an OSWorld desktop** by copying a published OSWorld base image to your own container registry and launching an interactive sandbox.
2. **Build a custom image** on top of the base image (using Claude Code as a concrete example) and inject API credentials at runtime without baking them into the image.

Complete only Step 1 if you just want to try the desktop.

- For base image selection (OSWorld1 vs OSWorld2), Dockerfile customization tips, and Docker-in-Docker (DinD) storage details, see the [Base Image Guide (Chinese)](docs/image-guide.zh-CN.md). The default OSWorld1 base image includes DinD storage support; Docker itself is not preinstalled.
- Building on the published base OCI image is strongly recommended. If you must migrate an existing Linux VM disk, see the [QCOW2 Migration Guide (Chinese)](docs/qcow2-to-oci.zh-CN.md). Converting a disk image does not guarantee Cube startup or OSWorld task compatibility.

## Prerequisites

- Python 3.11+ and [uv](https://docs.astral.sh/uv/).
- Tencent Cloud credentials with AGS permissions.
- Docker (`linux/amd64` build/pull support) and your own CCR or TCR repository.
- The pinned OSWorld1 base image is preconfigured in `.env.example` and can be pulled without registry credentials.

## Configuration (`.env`)

Run `make setup` first to install Python dependencies and create `.env` from `.env.example`, then fill in the variables you need:

| Variable | Required | Default | Description |
| --- | --- | --- | --- |
| `TENCENTCLOUD_SECRET_ID` / `TENCENTCLOUD_SECRET_KEY` | Yes | — | Tencent Cloud API credentials with AGS permissions (`TENCENTCLOUD_TOKEN` optional for STS). |
| `AGS_REGION` | No | `ap-guangzhou` | Target AGS region. |
| `OSWORLD_BASE_IMAGE` | Yes (`copy`/`build`) | Pinned OSWorld1 base | Source base image used for copying or Dockerfile builds; not run directly by AGS. |
| `CUSTOM_IMAGE` | Yes | — | Full image address in your own CCR/TCR repository, e.g. `ccr.ccs.tencentyun.com/<namespace>/osworld-base:v1` or `<instance>.tencentcloudcr.com/<namespace>/osworld-base:v1`. |
| `ROLE_ARN` | Private CCR/TCR only | — | CAM role ARN allowing AGS to pull from a private registry (set before Step 1 if your target CCR/TCR repository is private). |
| `AUTH_MODE` | No | `token` | Set to `none` only for temporary unauthenticated testing. |
| `ANTHROPIC_API_KEY` | Step 2 (`make claude`) | — | API key injected into the running sandbox; never baked into the image. |
| `ANTHROPIC_BASE_URL` / `ANTHROPIC_MODEL` | Optional (`make claude`) | — | Custom endpoint URL and model override for Claude Code. |

> [!NOTE]
> When pinning an image by digest in personal CCR (`*.ccs.tencentyun.com`), include an immutable tag (`<repo>:<tag>@sha256:<digest>`) rather than a tagless `@sha256:<digest>` reference.

## Step 1: Open a Desktop

```bash
cd examples/osworld-custom-image
make setup
# Edit .env: set cloud credentials, AGS_REGION, CUSTOM_IMAGE (and ROLE_ARN if using a private CCR/TCR repository).
docker login "your-registry-host"
make copy
make quickstart
```

- `make copy` pulls the base image and pushes an unmodified copy to `CUSTOM_IMAGE` (for example, `ccr.ccs.tencentyun.com/<namespace>/osworld-base:v1`). AGS runs the image from your own repository rather than directly from the official `ags-image` repository.
- `make run` is an alias for `make quickstart`.
- Because the base image is several gigabytes, the first `make copy` and first Tool preparation may take several minutes; the script logs Tool status every 10 seconds.

When ready, the script prints a Tool ID, an instance ID, and a noVNC URL. Open the URL in your browser to interact with the desktop (the desktop may finish rendering a few seconds after the URL appears).

### Default runtime behavior

- **Automatic snapshots**: Tool names include `auto-snapshot` so AGS builds and reuses snapshots automatically. The first launch of a new image is slower; you can still cold-start while the snapshot is `BUILDING`.
- **Resources & lifetime**: 8 vCPUs, 16 GiB memory, 20 GiB writable disk, and at least 4 GiB `/dev/shm`. Instances run for up to 1 hour.
- **Exposed ports**: `5000` (OSWorld API), `5910` (noVNC), `8080` (VLC HTTP, on demand), `9222` (Chrome DevTools, on demand).

Run `make clean` when you are finished.

## Step 2: Build a Custom Image (Claude Code Example)

Update `CUSTOM_IMAGE` in `.env` to a **new** image address—such as `ccr.ccs.tencentyun.com/<namespace>/osworld-claude:v1`—so you do not overwrite the base image copied in Step 1. If you no longer need the Step 1 desktop instance, run `make stop` or `make clean` first to avoid keeping two 8 vCPU / 16 GiB instances running at the same time.

Then build, push, and launch:

```bash
make build
make push
make custom
```

[Dockerfile.claude-code](Dockerfile.claude-code) installs a pinned Claude Code release (2.1.153) on top of `OSWORLD_BASE_IMAGE` while preserving `/sbin/init`, the `user` desktop account, and OSWorld services. You can modify it to install your own packages; always publish changes under a new immutable tag.

Once the sandbox is running, configure `ANTHROPIC_API_KEY` (and optionally `ANTHROPIC_BASE_URL` / `ANTHROPIC_MODEL`) in your local `.env`, then run:

```bash
make claude
```

The script uploads the credentials into a private runtime directory inside the running sandbox and launches Claude Code in a desktop terminal. Credentials are never baked into the image. Do not save an instance with live credentials as a shared snapshot.

## noVNC Authentication

Token authentication (`AUTH_MODE=token`) is enabled by default. The printed noVNC link already carries an instance token—treat the link as a secret and do not share it publicly. Run `make quickstart` (or `make custom` for the custom image) again to generate a fresh link.

To construct a noVNC URL yourself, fetch a token via `AcquireSandboxInstanceToken` and attach it to both the HTML page and the WebSocket path:

```python
from urllib.parse import urlencode

host = "5910-INSTANCE_ID.ap-guangzhou.tencentags.com"
token = "INSTANCE_TOKEN"
path = "websockify?" + urlencode({"token": token})
url = "https://" + host + "/vnc.html?" + urlencode({
    "autoconnect": "true", "resize": "scale",
    "access_token": token, "path": path,
})
```

For temporary testing, set `AUTH_MODE=none` before creating an instance to disable token authentication. Anyone with the URL can then access the desktop and command APIs; changing `AUTH_MODE` does not affect already running instances.

## Run OSWorld Benchmark

Follow the [OSWorld AGS example](../osworld-ags/README.md) to set up the benchmark, then point it to the Tool created here:

- Set `AGS_TEMPLATE` to the Tool ID printed by this example.
- Set `E2B_DOMAIN` to match your `AGS_REGION`.
- For OSWorld1, set `AGS_SUDO_PASSWORD=password`.

The benchmark runs its own agent and does not depend on Claude Code.

## Status, Smoke Check, and Cleanup

```bash
make snapshot  # Check snapshot status for quickstart and/or custom Tools
make smoke     # Optional: verify screenshot, noVNC, systemd, and /dev/shm in a separate Tool
make stop      # Stop running instances while keeping the Tools (useful for snapshot restore tests)
make clean     # Stop instances and delete all Tools created by this example in the current region
```

You do not need to run `make smoke` during normal usage. State files, screenshots, and smoke reports are stored under `.state/<region>/`. Keep `.state/` if creation or startup fails so retries and `make clean` can recover or clean up resources safely.
