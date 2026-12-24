# sandbox-code

`sandbox-code` is a code execution sandbox image. It is derived from the E2B code interpreter template and adds AGS runtime services.

> This image assumes AGS isolation. Local `make run` and `make test` use privileged containers with passwordless sudo. Some services rely on the AGS gateway for authentication. Run only trusted code on an isolated test host and keep ports bound to loopback without forwarding them.

## Contents

- `envd` on port `49983`
- Code service on port `49999`
- Jupyter server on container port `8888`
- Python, JavaScript, Java, R, and shell execution support from the template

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
ccr.ccs.tencentyun.com/ags-image/sandbox-code:<version>
```

`ccr.ccs.tencentyun.com/ags-image` is the official AGS image registry. Pushing to it requires maintainer credentials. For a personal image, override the registry or version:

```bash
make build CONTAINER_ENGINE=docker DOCKER_REGISTRY=ccr.ccs.tencentyun.com/your-namespace VERSION=dev
# Before deploying, log in to your registry and push the image you built.
docker push ccr.ccs.tencentyun.com/your-namespace/sandbox-code:dev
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
| `49999` | code service |

Stop the container:

```bash
make stop
```

## Test

```bash
make test
```

The test target starts the container, waits for `envd` and the code service health checks, runs the Go integration tests in [`test/`](./test/), and stops the container afterward.

## AGS Tool Ports

Declare at least these ports in `CustomConfiguration.Ports`:

```json
[
  {"Name": "envd", "Port": 49983, "Protocol": "TCP"},
  {"Name": "code", "Port": 49999, "Protocol": "TCP"}
]
```

## Deploy to Tencent Cloud AGS

After pushing the image, create an AGS custom Tool with `agr`:

```bash
agr doctor

export AGS_ROLE_ARN='qcs::cam::uin/<uin>:roleName/<role-name>'
export IMAGE="ccr.ccs.tencentyun.com/your-namespace/sandbox-code:dev"
export TOOL_NAME="sandbox-code-$(date +%s)"

cat > /tmp/ags-sandbox-code-config.json <<EOF
{
  "Image": "${IMAGE}",
  "ImageRegistryType": "personal",
  "Command": ["/init", "sleep", "inf"],
  "Ports": [
    {"Name": "envd", "Port": 49983, "Protocol": "TCP"},
    {"Name": "code", "Port": 49999, "Protocol": "TCP"}
  ],
  "Resources": {
    "CPU": "2",
    "Memory": "4Gi"
  },
  "Probe": {
    "HttpGet": {"Path": "/health", "Port": 49999, "Scheme": "HTTP"},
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
  --custom-configuration @/tmp/ags-sandbox-code-config.json \
  -o json --jq '.Data.ToolId')

instance_id=$(agr instance create \
  --tool-id "${tool_id}" \
  --timeout 10m \
  -o json --jq '.Data.InstanceId')

agr instance code run "${instance_id}" \
  -c 'print("hello from AGS custom image")'
```

Clean up test resources:

```bash
agr instance delete "${instance_id}" --yes --wait --ignore-not-found
agr tool delete "${tool_id}" --yes --wait
```
