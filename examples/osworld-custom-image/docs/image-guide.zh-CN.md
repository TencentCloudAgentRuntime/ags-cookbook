# OSWorld 基础镜像使用指南

本文面向需要基于 OSWorld 基础镜像进行定制、选型或修改运行配置的开发者。首次上手桌面体验与 Claude Code 端到端示例，请先阅读 [README](../README_zh.md)。

> [!TIP]
> 优先采用本文的 **base OCI + Dockerfile** 定制方式，可保留已验证的桌面、systemd 启动链路与存储适配。只有在已有 QCOW2 且必须保留完整虚拟机环境时，再参考 [QCOW2 迁移指南](qcow2-to-oci.zh-CN.md)——仅转换磁盘格式并不能保证在 Cube 中正常启动。

## 1. 选择基础镜像

| 镜像 | 适用场景 | 预装桌面与 API | DinD 存储适配 |
| --- | --- | --- | --- |
| **OSWorld1**（示例默认） | 常规 OSWorld 桌面任务与现有 Benchmark | 是 | 已适配（不预装 Docker） |
| **OSWorld2** | OSWorld2 任务（含需要 Docker 的任务） | 是 | 已适配（不预装 Docker） |

两套基础镜像均可公开拉取，无需登录镜像仓库。

**OSWorld1**：

```text
ccr.ccs.tencentyun.com/ags-image/osworld1-base:upstream-091f5ef1-server-0919a09-ags.2@sha256:b91a90cacd68d652d98d78cf83d16c39e191a69f18b8a866c94a5ea5b9a20f0f
```

**OSWorld2**：

```text
ccr.ccs.tencentyun.com/ags-image/osworld2-base:2026.06.24-ags.1-oci.3@sha256:81965719d54852fc367a0ebc9bc37ccfb45bc61c0cf17a4e19cca1cc83d5f9c8
```

### 版本与仓库约定

- **镜像用途隔离**：`OSWORLD_BASE_IMAGE` 仅用于本地复制（`make copy`）和 `docker build`，AGS 实际运行的是你推送到自有仓库的 `CUSTOM_IMAGE`。
- **固定版本，不覆盖 tag**：请始终固定基础镜像版本，避免使用 `latest`；每次更新自己的镜像时递增 tag（如 `v1` -> `v2`），便于复现实验与回退。
- **仓库类型与鉴权**：示例脚本会根据镜像域名自动识别 `ImageRegistryType`（`*.ccs.tencentyun.com` 为个人版 CCR、`*.tencentcloudcr.com` 为企业版 TCR，其余为自定义仓库）。若使用私有 CCR 或 TCR 仓库，请在 `.env` 中配置 `ROLE_ARN`。个人版 CCR 使用 digest 固定镜像时需保留不可变 tag（`<仓库>:<tag>@sha256:<digest>`）。
- **切换镜像前清理旧状态**：如需将 `.env` 从 OSWorld1 切换为 OSWorld2，或将 `CUSTOM_IMAGE` 换成新版本重跑示例，请先执行 `make clean`（或通过 `--state-dir` 指定新状态目录），以免与本地 `.state/` 中记录的旧镜像冲突。

## 2. 基于 Dockerfile 安装自己的软件

定制方式与常规容器镜像一致。下面以安装 `jq` 为例：

```dockerfile
ARG OSWORLD_BASE_IMAGE
FROM ${OSWORLD_BASE_IMAGE}

USER root
RUN apt-get update \
    && apt-get install -y --no-install-recommends jq \
    && rm -rf /var/lib/apt/lists/*
```

构建并推送到自己的 CCR 或 TCR 仓库（注意显式指定 `linux/amd64`）：

```bash
docker build --platform=linux/amd64 \
  --build-arg OSWORLD_BASE_IMAGE="<基础镜像地址>" \
  -t "<你的仓库域名>/<命名空间>/my-osworld:v1" .
docker push "<你的仓库域名>/<命名空间>/my-osworld:v1"
```

完成后将 `.env` 中的 `CUSTOM_IMAGE` 改为新地址，若此前运行过其他自定义镜像请先 `make clean`，再执行 `make custom` 启动验证。

### 定制时必须保留的约定

- **保留核心启动与桌面组件**：保留 `/sbin/init` 启动命令、`user` 桌面用户，以及 OSWorld API、桌面会话和 VNC/noVNC 服务；可以在此基础上安装软件、放入任务文件或新增后台 systemd 服务。
- **控制镜像体积**：下载缓存和临时解压文件尽量在同一条 `RUN` 指令中清理，减少拉取与快照制作耗时。
- **严禁写入密钥**：云凭证、模型 API Key 等敏感信息不要写进 Dockerfile 或层历史，应在实例启动后按需注入（参考 [README](../README_zh.md#第二步构建自定义镜像claude-code-示例) 中的 `make claude` 做法），也不要将已注入凭证的实例保存为共享快照。

## 3. 运行配置、快照与验证

示例在 [scripts/demo.py](../scripts/demo.py) 的 `tool_config()` 中定义了默认的沙箱规格与探针，如需自定义可按业务调整：

- **默认资源**：8 核 CPU、16 GiB 内存、20 GiB 可写磁盘，`/dev/shm` 至少 4 GiB（避免 Chrome 因共享内存不足崩溃，可在沙箱内用 `df -h /dev/shm` 核对）。
- **就绪探针**：默认对 `5000` 端口的 `/platform` 进行 HTTP 探活。
- **自动快照**：示例在 Tool 名称中包含 `auto-snapshot` 以开启自动快照。已有同镜像同配置的快照时会直接复用；快照尚未就绪时仍可冷启动，不必手动等待。更换镜像或资源配置后会重新触发快照构建。

常用检查与清理命令：

```bash
make snapshot  # 查看 quickstart 和/或 custom 工具的快照状态
make smoke     # 可选：独立验证截图、noVNC、systemd 和 /dev/shm
make stop      # 停止运行中的实例但保留 Tool（便于验证快照恢复）
make clean     # 停止实例并清理当前地域下本示例创建的所有 Tool
```

## 4. 暴露端口与访问鉴权

| 端口 | 用途 |
| --- | --- |
| `5000` | OSWorld API（截图、执行命令、文件上传与下载） |
| `5910` | noVNC（浏览器远程桌面） |
| `8080` | VLC HTTP 接口（由任务按需启用） |
| `9222` | Chrome DevTools 调试接口（由任务按需启用） |

默认启用 token 鉴权，手动拼接 noVNC 链接及 `AUTH_MODE=none` 说明见 [README 中的 noVNC 与鉴权](../README_zh.md#novnc-与鉴权)。

## 5. 在沙箱中使用 Docker（DinD 存储说明）

上面列出的 OSWorld1 与 OSWorld2 基础镜像均已适配 Docker-in-Docker（DinD），预先配置了 Docker 和 containerd 所需的数据目录，需要 Docker 的任务可在沙箱内直接安装并启动，无需自行挂载磁盘。

使用前请注意以下边界：

- 基础镜像**不预装 Docker**，请按任务要求自行安装并启动。
- Docker 镜像、构建缓存和 volume 会占用沙箱可写磁盘（默认 20 GiB），执行较大构建任务前建议先检查剩余空间：

  ```bash
  df -h /var/lib/docker /var/lib/containerd
  ```

- 该存储适配**不代表**可以对正在运行的嵌套 Docker 容器制作快照并恢复。
