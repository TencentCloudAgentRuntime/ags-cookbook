# Harbor AGS Provider

通过独立 Python Provider 在腾讯云 Agent Sandbox（AGS）运行 Harbor 任务。
管控面使用腾讯云 Python SDK，命令执行和文件传输直接使用 envd HTTP/Connect
接口，不使用 E2B SDK。envd 通过独立的只读 Image Volume 挂载，不写入任务镜像。

依赖固定在官方 Harbor 提交 `a215bfa03ccc026d22a0f11d5d6c51a8a46f0510`，
无需修改 Harbor 的注册表，无需访问内网 Git，也不把 Harbor 源码和历史带入 cookbook。

## 前置条件

- Python >= 3.12、Git、uv（>= 0.11）。
- 有权启动、获取实例令牌和停止 AGS 实例的腾讯云凭据，以及对应地域的 Linux 自定义工具。
- Dockerfile 任务需要 Docker、Buildx、Linux AMD64 构建能力和可写的镜像仓库。
  AGS 工具需要有拉取该仓库镜像的权限和网络访问能力。
- 工具需要能访问任务验证器所需的依赖下载地址。
- 已发布的 Linux AMD64 envd `0.5.14-oci` 镜像卷，其中 `/usr/bin/envd` 的属主
  为 `0:0`、权限为 `4755`，准备方式见下文。
- Tool 需要配置允许拉取镜像卷的 `RoleArn`；AGS 需要能访问任务镜像和镜像卷。
- 任务镜像需包含 Bash 和 tar，无需预装 envd；冒烟任务使用 Tool 的默认主镜像。

参考腾讯云[自定义镜像文档](https://cloud.tencent.com/document/product/1814/127487)
及 [Image Volume 文档](https://cloud.tencent.com/document/product/1814/141335)。

## 安装与运行

```bash
cd examples/harbor-ags
make setup
cp .env.example .env
# 编辑 .env 后，导出环境变量（不会自动读取 .env）：
set -a
. ./.env
set +a
make run
```

必填变量为 `TENCENTCLOUD_SECRET_ID`、`TENCENTCLOUD_SECRET_KEY`、`AGS_REGION`
、`AGS_TOOL` 和 `AGS_ENVD_IMAGE`。临时凭据可增加 `TENCENTCLOUD_SESSION_TOKEN`。
`.env` 不进入版本控制，变量值应使用兼容 shell 的引号。
冒烟任务使用 Oracle，不需要模型 API Key；预期 reward 为 `1.0`。
结果在 `.local/jobs/`，正常清理会停止沙箱。

## 准备 envd 镜像卷

使用仓库现有配方构建并发布一次，供不同任务共享。将 `AGS_ENVD_IMAGE` 设置为
自己的仓库地址和版本标签，完成 `docker login` 后，在仓库根目录执行：

```bash
docker buildx build --platform linux/amd64 --provenance=false --sbom=false \
  --build-arg ENVD_BUILD_REVISION="$(git rev-parse HEAD)" \
  -f examples/envd-oci-env/Dockerfile.envd-volume \
  -t "$AGS_ENVD_IMAGE" --push .
```

使用 `0.5.14-oci` 配方，不能直接换成任意原版 envd 镜像。其静态二进制支持继承主镜像的
OCI 用户、工作目录和环境变量。setuid 权限用于执行显式指定用户的命令，包括 Harbor
以 root 传输文件、创建输出目录；运行环境需要满足 `NoNewPrivs=0`，挂载不能带 `nosuid`。

每次启动通过 SDK 的 `StorageMounts.Image` 添加名为 `harbor-envd` 的只读挂载，
目标为 `/opt/harbor-envd`，启动 `/opt/harbor-envd/usr/bin/envd -port 49983`。
Tool 不应占用这个挂载名称或路径。主镜像保持原样，但启动命令替换为 envd，不执行原有
entrypoint。镜像卷只提供文件，不合并其 OCI 配置；更新 envd 卷不会使任务镜像构建缓存失效。
推荐使用不可变标签或受支持的
`tag@sha256:...` 引用；首次使用时 AGS 会准备镜像卷，提前预热可减少启动等待。

命令用户优先级：显式 `exec(user=...)`、Harbor 阶段默认用户、`--ek user=...`、
主镜像 OCI 用户。任务 `workdir` 覆盖镜像实际工作目录；相对命令及文件路径基于该目录解析。
Provider 不再向任务 Dockerfile 追加 envd 或 `USER root`。

## Dockerfile 与真实 Terminal-Bench 验证

设置不带标签的 `AGS_REGISTRY_REPOSITORY`，先用
`docker login <registry>` 登录镜像仓库。Provider 构建 Linux AMD64 镜像、
使用原始 Dockerfile 构建、推送镜像，并使用推送后的 digest 启动沙箱；
保留 Dockerfile 专属的 ignore 规则。
未指定 `--force-build` 时，如果任务生成的缓存标签已存在，则按标签复用镜像。
设置了 `docker_image` 的任务直接使用该镜像，即使配置构建仓库也不构建包装镜像，
此时本机无需 Docker。任务同时具备 `docker_image` 和 Dockerfile 时，
`--force-build` 会使用原始 Dockerfile 重新构建（需配置构建仓库）；没有 Dockerfile
的任务即便指定 `--force-build` 也会回退复用 `docker_image` 或 Tool 默认镜像。
CCR 个人版仓库应与 AGS 工具位于同一地域；跨地域查询可能返回
`ResourceNotFound.Image`，即使本机 Docker 可以拉取。私有镜像还需要工具具备拉取授权。

```bash
make run TASK=/path/to/harbor-task
# TCR 企业版：
make run TASK=/path/to/harbor-task REGISTRY_TYPE=enterprise ENVD_REGISTRY_TYPE=enterprise

# 下载固定版本的 db-wal-recovery，并强制从原始 Dockerfile 构建：
make terminal-bench
# TCR 企业版：make terminal-bench REGISTRY_TYPE=enterprise ENVD_REGISTRY_TYPE=enterprise
```

验证脚本在 `.local/` 下载 Terminal-Bench 2 的固定提交。只在任务本地副本中移除
预构建镜像配置并增加 `/app/recovered.json` 产物回收；Dockerfile、任务说明、
Oracle 解答和验证器保持原样。脚本检查 reward 为 `1.0` 且回收 JSON 有 11 条记录。
这是基础设施验证，不是模型成绩。来源记录、日志、结果及产物保存在
`.local/terminal-bench/`。

真实运行会创建计费实例并向镜像仓库推送镜像。沙箱正常结束后停止，推送的镜像需自行清理。
不要提交下载的任务、镜像、凭据、虚拟环境或运行产物。

## 接入 Harbor 与配置

```bash
uv run --locked harbor run -p tasks/ags-smoke -a oracle \
  -e harbor_ags.environment:AGSEnvironment \
  --ek sandbox_timeout_sec=1200 --jobs-dir .local/jobs
```

配置文件使用 `environment.import_path = "harbor_ags.environment:AGSEnvironment"`。
此独立包使用导入路径选择 Provider，不能直接写内置名称 `-e ags`。
SDK 凭据保留在宿主进程，不要作为任务环境变量传入沙箱。

| 设置 | 说明 |
| --- | --- |
| `TENCENTCLOUD_SECRET_ID`, `TENCENTCLOUD_SECRET_KEY` | 必填云 API 凭据 |
| `TENCENTCLOUD_SESSION_TOKEN` | 可选临时凭据令牌（也接受 `TENCENTCLOUD_TOKEN`） |
| `AGS_REGION` | 必填工具地域 |
| `AGS_TOOL` / `--ek tool=...` | 工具名称或 `sdt-...` ID |
| `AGS_REGISTRY_REPOSITORY` / `--ek registry_repository=...` | 构建产物仓库，不带标签 |
| `AGS_ENVD_IMAGE` / `--ek envd_image=...` | 必填 envd 镜像卷，包含标签或 digest |
| `--ek envd_image_registry_type=...` | 镜像卷仓库类型：`personal`（默认）或 `enterprise` |
| `AGS_DOMAIN` | envd 域名后缀，默认 `<region>.tencentags.com` |
| `AGS_ENDPOINT` | 云 API 域名，默认 `ags.tencentcloudapi.com` |
| `--ek image_registry_type=...` | `personal`（默认）、`enterprise` 或 `custom` |
| `--ek user=...` | 可选命令用户覆盖（用户名或 `/etc/passwd` 中的数字 UID）；默认继承主镜像 OCI 用户 |
| `--ek sandbox_timeout_sec=...` | 沙箱存活时间，默认 3600 秒，范围 300–86400 |
| `--ek request_timeout_sec=...` | API 和 envd 空闲超时，默认 120 秒，最小 2 秒 |

## 支持范围与排障

支持单容器 Linux AMD64 任务、命令输出和退出码、文件及 tar 目录传输。
上传兼容 envd 原始字节接口与旧版 multipart 格式。
不支持 Docker Compose、宿主挂载、SSH stream 和 Harbor 分阶段网络策略；
网络策略需在 AGS 工具配置。

- 构建或推送失败：检查 Buildx、AMD64 支持、仓库登录与权限、基础镜像及 envd 镜像访问。
- 启动失败：检查工具地域、主镜像及镜像卷仓库类型、拉取权限、Tool RoleArn 和
  49983 端口健康检查；非 root 主镜像还需检查 envd 二进制属主及 setuid 权限。
- 镜像解析返回 `FailedOperation.DependencyUnavailable`：可能是 AGS 无法访问仓库。
  本机推送成功不代表 AGS 具备拉取网络条件。
- CCR 个人版使用标签或 `tag@sha256:...`，不支持只提供
  `repository@sha256:...`。构建器会在 digest 前保留标签。
- 验证器下载超时：检查沙箱访问 GitHub/PyPI 的能力。需要手工补依赖的运行不能算无人干预通过。
- 任务设置了 `docker_image` 时通常使用该镜像；有 Dockerfile 和构建仓库时，
  `--force-build` 可强制重新构建。
- `--no-delete` 会保留沙箱到其存活时间到期。

## 测试、升级与许可证

```bash
make test
make check
make build
```

单元测试 mock 云 API 和 HTTP，不需要真实凭据。`check` 执行 Ruff 和 ty，
`build` 输出 wheel 和源码包。更新 Harbor 固定提交后，要重新生成 `uv.lock`，
运行测试并重跑真实任务验证。

2026-12-07 已使用固定的 Harbor 和 Terminal-Bench 提交完成 Image Volume 验证：
从原始 `db-wal-recovery` Dockerfile 构建并推送 CCR，在香港 AGS 上挂载独立只读 envd 卷运行。
未经修改的验证器 7 项测试全部通过，reward 为 `1.0`，回收到 11 条 JSON 记录。
运行中确认主镜像不存在 `/usr/bin/envd`，PID 1 执行挂载的二进制。没有手工补充验证器依赖。

独立非 root 镜像检查验证了 UID 10001、OCI 工作目录及环境继承、显式 root 执行、
只读卷及 `0:0`/`4755` 权限、2 MiB 二进制文件及目录往返和命令超时。
使用 Tool 默认主镜像的冒烟任务 reward 同样为 `1.0`。已确认本轮实例全部停止，
临时 Tool、验证镜像和专用本地构建器已清理。

采用 Apache-2.0，见 [LICENSE](LICENSE) 和
[第三方声明](THIRD_PARTY_NOTICES.md)。保留上游版权和归属声明；分发镜像、
二进制依赖或任务数据时，还需遵守对应组件的许可证。
