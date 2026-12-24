# sandbox-aio

`sandbox-aio` 是 all-in-one 沙箱镜像。适用于一个沙箱同时需要代码执行、浏览器自动化、VS Code、WebShell 和健康检查的场景。

> 本镜像面向 AGS 隔离环境。本地 `make run` 和 `make test` 使用特权容器，容器内提供免密 sudo，部分服务依赖 AGS 网关鉴权。请仅在隔离测试机运行可信代码，保持端口仅绑定本机，不要向外转发。

## 包含内容

- `49983` 端口上的 `envd`
- `49999` 端口上的 code service
- `9000` 端口上的 nginx gateway
- 通过 `/novnc/` 和 `/cdp/` 访问 Chromium 与 noVNC
- 通过 AGS 浏览器鉴权访问 VS Code 时，从网关首页 `/` 或 `/vscode-sw-boot.html` 进入。首次直接打开 `/vscode/` 可能在 Service Worker 就绪前建立连接，导致 WebSocket 缺少访问令牌。
- 通过 `/ttyd/` 访问 WebShell
- 通过 `/health` 进行健康检查

## 构建

```bash
make build
```

构建后运行测试：

```bash
make test
```

Go 集成测试需要 Go 1.24 或更高版本。

默认 tag 从 [`version`](./version) 读取：

```text
ccr.ccs.tencentyun.com/ags-image/sandbox-aio:<version>
```

`ccr.ccs.tencentyun.com/ags-image` 是 AGS 官方镜像仓库。推送到该仓库需要维护者权限。测试个人镜像时可以覆盖仓库或版本：

```bash
make build CONTAINER_ENGINE=docker DOCKER_REGISTRY=ccr.ccs.tencentyun.com/your-namespace VERSION=dev
# 部署前，登录仓库并推送本次构建的镜像。
docker push ccr.ccs.tencentyun.com/your-namespace/sandbox-aio:dev
```

该镜像当前仅支持 `linux/amd64`。Dockerfile 通过 build args 固定 npm CLI 包和 code-server 版本，升级时需要显式调整版本。

## 本地运行

```bash
make run
```

`make run` 在前台运行。请在另一个终端执行 `curl` 和 `make stop`。如果构建时指定了 `DOCKER_REGISTRY` 或 `VERSION`，运行 `make run` 和 `make test` 时请使用相同的值。

本地容器只会把服务绑定到 `127.0.0.1`：

| 本地端口 | 服务 |
| --- | --- |
| `49983` | `envd` |
| `49999` | code service |
| `9000` | nginx gateway |

快速检查：

```bash
curl http://localhost:9000/ping
curl http://localhost:9000/health
```

停止容器：

```bash
make stop
```

## 测试

```bash
make test
```

测试目标会启动容器，检查 `/ping`、`/health`、`envd` 和 code service 的健康状态，运行 [`test/`](./test/) 下的 Go 集成测试，并在结束后停止容器。

## AGS Tool 端口配置

至少在 `CustomConfiguration.Ports` 中声明以下端口：

```json
[
  {"Name": "envd", "Port": 49983, "Protocol": "TCP"},
  {"Name": "code", "Port": 49999, "Protocol": "TCP"},
  {"Name": "gateway", "Port": 9000, "Protocol": "TCP"}
]
```

## 部署到腾讯云 AGS

镜像推送后，可以使用 `agr` 创建 AGS 自定义 Tool：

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

清理测试资源：

```bash
agr instance delete "${instance_id}" --yes --wait --ignore-not-found
agr tool delete "${tool_id}" --yes --wait
```
