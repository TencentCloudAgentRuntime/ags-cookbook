# sandbox-browser

`sandbox-browser` is a browser automation sandbox image. It provides Chromium, CDP, noVNC, nginx routing, and AGS runtime access.

> This image assumes AGS isolation. Local `make run` and `make test` use privileged containers with passwordless sudo. Some services rely on the AGS gateway for authentication. Run only trusted code on an isolated test host and keep ports bound to loopback without forwarding them.

## Contents

- `envd` on port `49983`
- nginx browser gateway on port `9000`
- Chromium remote debugging through `/cdp/`
- noVNC through `/novnc/`
- Health check through `/ping`

## Build

```bash
make build
```

Run tests after building:

```bash
make test
```

The default tag is read from [`version`](./version):

```text
ccr.ccs.tencentyun.com/ags-image/sandbox-browser:<version>
```

`ccr.ccs.tencentyun.com/ags-image` is the official AGS image registry. Pushing to it requires maintainer credentials. For a personal image, override the registry or version:

```bash
make build CONTAINER_ENGINE=docker DOCKER_REGISTRY=ccr.ccs.tencentyun.com/your-namespace VERSION=dev
# Before deploying, log in to your registry and push the image you built.
docker push ccr.ccs.tencentyun.com/your-namespace/sandbox-browser:dev
```

This image currently supports `linux/amd64` only.

## Local Run

```bash
make run
```

`make run` runs in the foreground. Use a second terminal for `curl` and `make stop`. If you set `DOCKER_REGISTRY` or `VERSION` at build time, pass the same values to `make run` and `make test`.

The local container binds services to `127.0.0.1` only:

| Local port | Service |
| --- | --- |
| `49983` | `envd` |
| `9000` | nginx browser gateway |

Quick check:

```bash
curl http://localhost:9000/ping
curl -fsS --retry 10 --retry-delay 1 http://localhost:9000/cdp/json/version
```

Stop the container:

```bash
make stop
```

## Test

```bash
make test
```

Tests require Go 1.23 or later. The test target starts the container, waits for `/ping`, CDP, and `envd` health checks, runs the Go integration tests in [`test/`](./test/), and stops the container afterward.

## AGS Tool Ports

Declare at least these ports in `CustomConfiguration.Ports`:

```json
[
  {"Name": "envd", "Port": 49983, "Protocol": "TCP"},
  {"Name": "browser", "Port": 9000, "Protocol": "TCP"}
]
```

## Deploy to Tencent Cloud AGS

The gateway can answer `/ping` before Chromium is ready. The AGS probe below checks `/cdp/json/version` to wait for the browser.

After pushing the image, create an AGS custom Tool with `agr`:

```bash
agr doctor

export AGS_ROLE_ARN='qcs::cam::uin/<uin>:roleName/<role-name>'
export IMAGE="ccr.ccs.tencentyun.com/your-namespace/sandbox-browser:dev"
export TOOL_NAME="sandbox-browser-$(date +%s)"

cat > /tmp/ags-sandbox-browser-config.json <<EOF
{
  "Image": "${IMAGE}",
  "ImageRegistryType": "personal",
  "Command": ["/init", "sleep", "inf"],
  "Ports": [
    {"Name": "envd", "Port": 49983, "Protocol": "TCP"},
    {"Name": "browser", "Port": 9000, "Protocol": "TCP"}
  ],
  "Resources": {
    "CPU": "2",
    "Memory": "4Gi"
  },
  "Probe": {
    "HttpGet": {"Path": "/cdp/json/version", "Port": 9000, "Scheme": "HTTP"},
    "ReadyTimeoutMs": 25000,
    "ProbeTimeoutMs": 2000,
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
  --custom-configuration @/tmp/ags-sandbox-browser-config.json \
  -o json --jq '.Data.ToolId')

instance_id=$(agr instance create \
  --tool-id "${tool_id}" \
  --timeout 10m \
  -o json --jq '.Data.InstanceId')

agr instance browser vnc "${instance_id}" -o json
```

Clean up test resources:

```bash
agr instance delete "${instance_id}" --yes --wait --ignore-not-found
agr tool delete "${tool_id}" --yes --wait
```
