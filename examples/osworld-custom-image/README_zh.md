# 在 AGS 上自定义 OSWorld 镜像

本示例演示在 Agent Sandbox（AGS）上使用和定制 OSWorld 镜像的完整流程：

1. **打开 OSWorld 桌面**：将官方 OSWorld 基础镜像复制到自己的镜像仓库，一键创建沙箱工具并启动可交互桌面。
2. **构建自定义镜像**：基于基础镜像构建安装 Claude Code 的派生镜像，并在沙箱启动后动态注入凭证（不将密钥打进镜像）。

如果只想先体验桌面，完成第一步即可。

- 更多镜像定制细节（OSWorld1 / OSWorld2 选型、Dockerfile 规范、端口与 DinD 存储说明）见[基础镜像使用指南](docs/image-guide.zh-CN.md)。默认 OSWorld1 基础镜像已适配 Docker-in-Docker（DinD）所需存储，但不预装 Docker。
- 强烈推荐基于已发布的基础 OCI 镜像定制。如果必须迁移现有 Linux 虚拟机磁盘，请参考[QCOW2 迁移指南](docs/qcow2-to-oci.zh-CN.md)。直接转换磁盘格式不保证在 Cube 中正常启动或兼容全部任务。

## 准备

- Python 3.11+ 和 [uv](https://docs.astral.sh/uv/)。
- 具有 AGS 权限的腾讯云凭证。
- Docker（支持拉取和构建 `linux/amd64` 镜像）以及自己的 CCR 或 TCR 仓库。
- `.env.example` 已预置固定版本的 OSWorld1 基础镜像地址，拉取基础镜像无需登录仓库。

## 配置 `.env`

先执行 `make setup` 安装依赖并从 `.env.example` 生成 `.env`，再按需填写以下环境变量：

| 变量 | 是否必填 | 默认值 | 说明 |
| --- | --- | --- | --- |
| `TENCENTCLOUD_SECRET_ID` / `TENCENTCLOUD_SECRET_KEY` | 必填 | — | 具有 AGS 权限的腾讯云 API 凭证（使用临时凭证时可额外填写 `TENCENTCLOUD_TOKEN`）。 |
| `AGS_REGION` | 选填 | `ap-guangzhou` | 目标 AGS 地域。 |
| `OSWORLD_BASE_IMAGE` | 复制/构建时必填 | 固定版 OSWorld1 | 源基础镜像地址，仅用于复制和构建，不直接用于创建沙箱。 |
| `CUSTOM_IMAGE` | 必填 | — | 自己 CCR/TCR 仓库中的完整镜像地址，如 `ccr.ccs.tencentyun.com/<命名空间>/osworld-base:v1` 或 `<实例>.tencentcloudcr.com/<命名空间>/osworld-base:v1`。 |
| `ROLE_ARN` | 私有 CCR/TCR 必填 | — | 允许 AGS 拉取私有镜像的 CAM 授权角色 ARN（若目标 CCR/TCR 仓库为私有，请在第一步前配置）。 |
| `AUTH_MODE` | 选填 | `token` | 默认开启 token 鉴权；仅临时测试时可设为 `none`。 |
| `ANTHROPIC_API_KEY` | 第二步 `make claude` 必填 | — | 模型 API Key，启动后注入沙箱，不会写入镜像。 |
| `ANTHROPIC_BASE_URL` / `ANTHROPIC_MODEL` | 选填（`make claude`） | — | 自定义模型接口地址和指定模型名称。 |

> [!NOTE]
> 在个人版 CCR（`*.ccs.tencentyun.com`）中通过 digest 固定镜像时，必须保留不可变 tag（`<仓库>:<tag>@sha256:<digest>`），不能使用无 tag 的 `@sha256:<digest>` 引用。

## 第一步：打开桌面

```bash
cd examples/osworld-custom-image
make setup
# 编辑 .env：填写腾讯云凭证、AGS_REGION、自己仓库中的 CUSTOM_IMAGE（私有 CCR/TCR 仓库需填写 ROLE_ARN）
docker login "你的仓库域名"
make copy
make quickstart
```

- `make copy` 会将基础镜像原样复制到 `CUSTOM_IMAGE`（例如 `ccr.ccs.tencentyun.com/<命名空间>/osworld-base:v1`），不安装额外软件。AGS 运行的是你仓库中的镜像，不直接运行官方 `ags-image` 仓库中的基础镜像。
- `make run` 与 `make quickstart` 等价。
- 基础镜像体积较大（数 GB），首次执行 `make copy` 与首次准备沙箱工具可能需要数分钟；期间终端会每 10 秒打印一次状态。

启动成功后，终端会输出沙箱工具 ID（Tool ID）、实例 ID 和 noVNC 链接。用浏览器打开链接即可操作桌面（桌面画面可能在链接输出几秒后呈现）。

### 默认运行行为

- **自动快照**：示例会在工具名称中加入 `auto-snapshot`，自动制作并复用快照。新镜像首次启动会慢一些；快照处于 `BUILDING` 时也可冷启动，不必手动等待。
- **默认规格与时长**：8 核 CPU、16 GiB 内存、20 GiB 可写磁盘，`/dev/shm` 至少 4 GiB；实例最长运行 1 小时。
- **暴露端口**：`5000`（OSWorld API）、`5910`（noVNC）、`8080`（VLC HTTP，按需启用）、`9222`（Chrome 调试接口，按需启用）。

不再使用时运行 `make clean` 清理资源。

## 第二步：构建自定义镜像（Claude Code 示例）

在 `.env` 中将 `CUSTOM_IMAGE` 改为**新的**镜像地址（例如 `ccr.ccs.tencentyun.com/<命名空间>/osworld-claude:v1`），不要覆盖第一步复制的基础镜像。如果不再需要第一步的桌面实例，建议先执行 `make stop` 或 `make clean`，避免同时保留两个 8 核 16 GiB 实例计费。

随后构建、推送并启动：

```bash
make build
make push
make custom
```

[Dockerfile.claude-code](Dockerfile.claude-code) 会在基础镜像上安装固定版本的 Claude Code（2.1.153），同时保留 `/sbin/init`、`user` 桌面用户和 OSWorld 服务。你可以修改该 Dockerfile 安装自己的软件；每次变更内容请使用新的版本号 tag，不要覆盖已有 tag。

实例启动后，在本地 `.env` 中填写 `ANTHROPIC_API_KEY`（使用自定义接入点或指定模型时可补充 `ANTHROPIC_BASE_URL` / `ANTHROPIC_MODEL`），然后执行：

```bash
make claude
```

脚本会将凭证写入运行中沙箱的私有临时目录，并在桌面终端自动打开 Claude Code。凭证不会写入容器镜像；请勿将已注入凭证的运行环境保存为供他人使用的快照。

## noVNC 与鉴权

默认启用 token 鉴权（`AUTH_MODE=token`），脚本输出的 noVNC 链接已包含访问 token。链接本身即访问凭证，请勿公开分享。需要刷新链接时，重新运行 `make quickstart`（查看定制镜像桌面则运行 `make custom`）即可。

如需自行拼接链接，请先调用 `AcquireSandboxInstanceToken` 获取实例 token，并同时附带在页面参数和 WebSocket 路径中：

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

临时测试可在创建实例前将 `AUTH_MODE` 设为 `none` 以关闭鉴权。此时任何拿到地址的人都能访问桌面和命令接口，请谨慎使用；修改此配置不会影响已运行的实例。

## 运行 OSWorld Benchmark

按[OSWorld AGS 示例](../osworld-ags/README_zh.md)安装 Benchmark 后，对接本示例创建的 Tool：

- 将 `AGS_TEMPLATE` 设为本示例输出的 Tool ID。
- 将 `E2B_DOMAIN` 设为与 `AGS_REGION` 对应的地域域名。
- 使用 OSWorld1 时设置 `AGS_SUDO_PASSWORD=password`。

Benchmark 使用自带 agent，与本例中安装的 Claude Code 无关。

## 状态查看、自检与清理

```bash
make snapshot  # 查看 quickstart 和/或 custom 工具的快照状态
make smoke     # 可选：另建工具验证截图、noVNC、systemd 和 /dev/shm，完成后自动停止实例
make stop      # 停止当前运行中的实例但保留 Tool（便于验证快照恢复）
make clean     # 停止实例并删除本示例在当前地域创建的所有沙箱工具（含 smoke）
```

日常体验无需运行 `make smoke`。本地 `.state/<地域>/` 目录用于记录工具与实例状态，以及自检生成的截图和报告；如果创建或启动中途失败，请保留该目录以便安全重试或执行 `make clean` 清理资源。
