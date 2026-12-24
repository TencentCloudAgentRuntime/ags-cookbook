# sandbox-code

`sandbox-code` 是代码执行沙箱镜像。它基于 E2B code interpreter 模板构建，并额外加入 AGS 运行时服务。

> 本镜像面向 AGS 隔离环境。本地 `make run` 和 `make test` 使用特权容器，容器内提供免密 sudo，部分服务依赖 AGS 网关鉴权。请仅在隔离测试机运行可信代码，保持端口仅绑定本机，不要向外转发。

## 包含内容

- `49983` 端口上的 `envd`
- `49999` 端口上的 code service
- 容器内部 `8888` 端口上的 Jupyter server
- 模板内置的 Python、JavaScript、Java、R 和 Shell 执行能力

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
ccr.ccs.tencentyun.com/ags-image/sandbox-code:<version>
```

`ccr.ccs.tencentyun.com/ags-image` 是 AGS 官方镜像仓库。推送到该仓库需要维护者权限。测试个人镜像时可以覆盖仓库或版本：

```bash
make build CONTAINER_ENGINE=docker DOCKER_REGISTRY=ccr.ccs.tencentyun.com/your-namespace VERSION=dev
# 部署前，登录仓库并推送本次构建的镜像。
docker push ccr.ccs.tencentyun.com/your-namespace/sandbox-code:dev
```

该镜像当前仅支持 `linux/amd64`。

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

停止容器：

```bash
make stop
```

## 测试

```bash
make test
```

测试目标会启动容器、等待 `envd` 和 code service 健康检查通过、运行 [`test/`](./test/) 下的 Go 集成测试，并在结束后停止容器。

## AGS Tool 端口配置

至少在 `CustomConfiguration.Ports` 中声明以下端口：

```json
[
  {"Name": "envd", "Port": 49983, "Protocol": "TCP"},
  {"Name": "code", "Port": 49999, "Protocol": "TCP"}
]
```

## 部署到腾讯云 AGS

镜像推送后，可以使用 `agr` 创建 AGS 自定义 Tool：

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

清理测试资源：

```bash
agr instance delete "${instance_id}" --yes --wait --ignore-not-found
agr tool delete "${tool_id}" --yes --wait
```
