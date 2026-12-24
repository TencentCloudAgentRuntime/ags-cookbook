# AGS Preset Sandbox Image References

These directories provide Dockerfile references for Tencent Cloud AGS preset sandbox tools. Use them to understand the image layout, inspect the runtime services, or start a custom Tool image from the closest preset.

| Directory | Preset sandbox tool | Contents |
| --- | --- | --- |
| [`sandbox-code`](./sandbox-code/) | Code interpreter | Code execution, file and process APIs, Jupyter, and code service |
| [`sandbox-browser`](./sandbox-browser/) | Browser sandbox | Chromium, CDP, noVNC, nginx browser gateway, and AGS runtime access |
| [`sandbox-aio`](./sandbox-aio/) | All-in-one sandbox | Code interpreter, browser, VS Code, WebShell, and gateway health checks |

Each `sandbox-*` directory builds from its local `Dockerfile` and includes a local `Makefile`.

The default image registry, `ccr.ccs.tencentyun.com/ags-image`, is the official AGS image registry. Pulling or tagging local images with that registry is expected. Pushing to it requires maintainer credentials; users publishing their own images should override `DOCKER_REGISTRY`.

Current images are `linux/amd64` only because the Dockerfiles use amd64-specific upstream binaries.

Third-party source notes are in [`THIRD_PARTY_NOTICES.md`](./THIRD_PARTY_NOTICES.md).
