# sandbox-aio

`sandbox-aio` is an all-in-one sandbox image for workflows that need code execution, browser automation, VS Code, WebShell, and gateway health checks in one sandbox.

> This image assumes AGS isolation. Local `make run` and `make test` use privileged containers with passwordless sudo. Some services rely on the AGS gateway for authentication. Run only trusted code on an isolated test host and keep ports bound to loopback without forwarding them.

## Contents

- `envd` on port `49983`
- Code service on port `49999`
- nginx gateway on port `9000`
- Chromium and noVNC through `/cdp/` and `/novnc/`
- For authenticated VS Code access, use the gateway home page `/` or `/vscode-sw-boot.html`. On a first visit, opening `/vscode/` directly can start a WebSocket without the access token before the service worker is ready.
- WebShell through `/ttyd/`
- Health check through `/health`

## Build

```bash
make build
```

Run tests after building:

```bash
make test
```

The Go integration tests require Go 1.24 or newer.

The default tag is read from [`version`](./version):

```text
ccr.ccs.tencentyun.com/ags-image/sandbox-aio:<version>
```

`ccr.ccs.tencentyun.com/ags-image` is the official AGS image registry. Pushing to it requires maintainer credentials. For a personal image, override the registry or version:

```bash
make build CONTAINER_ENGINE=docker DOCKER_REGISTRY=ccr.ccs.tencentyun.com/your-namespace VERSION=dev
# Before deploying, log in to your registry and push the image you built.
docker push ccr.ccs.tencentyun.com/your-namespace/sandbox-aio:dev
```

This image currently supports `linux/amd64` only. The Dockerfile pins npm CLI packages and code-server through build args so upgrades are explicit.

## Local Run

```bash
make run
```

`make run` runs in the foreground. Use a second terminal for `curl` and `make stop`. If you set `DOCKER_REGISTRY` or `VERSION` at build time, pass the same values to `make run` and `make test`.

The local container binds services to `127.0.0.1` only:

| Local port | Service |
| --- | --- |
| `49983` | `envd` |
| `49999` | code service |
| `9000` | nginx gateway |

Quick checks:

```bash
curl http://localhost:9000/ping
curl http://localhost:9000/health
```

Stop the container:

```bash
make stop
```

## Test

```bash
make test
```

The test target starts the container, checks `/ping`, `/health`, `envd`, and the code service, runs the Go integration tests in [`test/`](./test/), and stops the container afterward.

## AGS Tool Ports

Declare at least these ports in `CustomConfiguration.Ports`:

```json
[
  {"Name": "envd", "Port": 49983, "Protocol": "TCP"},
  {"Name": "code", "Port": 49999, "Protocol": "TCP"},
  {"Name": "gateway", "Port": 9000, "Protocol": "TCP"}
]
```

## Deploy to Tencent Cloud AGS

After pushing the image, create an AGS custom Tool with `agr`:

```bash
agr doctor

export AGS_ROLE_ARN='qcs::cam::uin/<uin>:roleName/<role-name>'
export IMAGE="ccr.ccs.tencentyun.com/your-namespace/sandbox-aio:dev"
export TOOL_NAME="sandbox-aio-$(date +%s)"

cat > /tmp/ags-sandbox-aio-config.json <<EOF
{
  "Image": "${IMAGE}",
  "ImageRegistryType": "personal",
  "Command": ["/init", "sleep", "inf"],
  "Ports": [
    {"Name": "envd", "Port": 49983, "Protocol": "TCP"},
    {"Name": "code", "Port": 49999, "Protocol": "TCP"},
    {"Name": "gateway", "Port": 9000, "Protocol": "TCP"}
  ],
  "Resources": {
    "CPU": "4",
    "Memory": "8Gi"
  },
  "Probe": {
    "HttpGet": {"Path": "/health", "Port": 9000, "Scheme": "HTTP"},
    "ReadyTimeoutMs": 30000,
    "ProbeTimeoutMs": 3000,
    "ProbePeriodMs": 1000,
    "SuccessThreshold": 1,
    "FailureThreshold": 100
  }
}
EOF

tool_id=$(agr tool create --wait \
  --tool-name "${TOOL_NAME}" \
  --tool-type custom \
  --role-arn "${AGS_ROLE_ARN}" \
  --default-timeout 10m \
  --network-configuration '{"NetworkMode":"PUBLIC"}' \
  --custom-configuration @/tmp/ags-sandbox-aio-config.json \
  -o json --jq '.Data.ToolId')

instance_id=$(agr instance create \
  --tool-id "${tool_id}" \
  --timeout 10m \
  -o json --jq '.Data.InstanceId')

agr instance exec "${instance_id}" -o json -- \
  curl -fsS http://127.0.0.1:9000/health

agr instance code run "${instance_id}" \
  -c 'print("hello from AGS all-in-one image")'
```

Clean up test resources:

```bash
agr instance delete "${instance_id}" --yes --wait --ignore-not-found
agr tool delete "${tool_id}" --yes --wait
```
