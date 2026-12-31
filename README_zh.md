# Agent Sandbox Cookbook

用于腾讯云 Agent Sandbox / AGS 的教程、示例与调试工具集合。

## 仓库内容

- **tutorials/**：SDK / Notebook 教程
  - 在非 root 沙箱中设置内核参数：[E2B](./tutorials/sdk/e2b/e2b_sysctl.ipynb) · [云 API（Python）](./tutorials/yunapi/python/sysctl.ipynb) · [Go](./tutorials/sdk/go/README_zh.md#非-root-沙箱内核参数)
- **examples/**：可运行的浏览器、代码、移动端、Go、OSWorld 示例
- **dockerfiles/**：自定义 Tool 镜像与预置沙箱镜像参考；详见 [`dockerfiles/README_zh.md`](./dockerfiles/README_zh.md)
- **benchmarks/** 目录包含 [k6 压测脚本](./benchmarks/k6/README.md)。
- **utils/**：调试辅助工具及经过验证的 envd 等运行时源码组件

## 环境要求

### 本地工具

- `uv`
- `python3`
- `go`（Go 示例需要）
- `git`
- Docker 对部分流程有帮助，但不是每个示例都必需

### Python 版本

- `examples/` 下多数 Python 示例要求 **Python >= 3.12**
- `examples/osworld-ags` 当前要求 **Python 3.10**
- 建议统一使用 `uv` 管理解释器。

### agr CLI

部分基于 CLI 的示例以及 [`tencent-ags` Agent Skill](https://github.com/TencentCloudAgentRuntime/ags-cli/tree/main/skills/tencent-ags) 使用 `agr` CLI：

```bash
# 一键安装（macOS / Linux）
curl -fsSL https://github.com/TencentCloudAgentRuntime/ags-cli/releases/latest/download/install.sh | sh

# 或通过 go install
go install github.com/TencentCloudAgentRuntime/ags-cli/cmd/agr@latest

agr version -o json
```

## 常用环境变量

### AGS / E2B 兼容运行时

```bash
export E2B_API_KEY="your_ags_api_key"
export E2B_DOMAIN="ap-guangzhou.tencentags.com"
```

### 腾讯云控制面示例

```bash
export TENCENTCLOUD_SECRET_ID="your_secret_id"
export TENCENTCLOUD_SECRET_KEY="your_secret_key"
export TENCENTCLOUD_REGION="ap-guangzhou"
```

## 快速开始

### 1. 查看所有示例

```bash
make examples-list
```

### 2. 运行单个示例

大多数示例目录都提供本地 `make run`：

```bash
make example-setup EXAMPLE=mini-rl
make example-run EXAMPLE=mini-rl
```

你也可以直接进入某个 example 目录，执行它自己的 `make setup` / `make run`。

## 示例概览

| 示例 | 技术栈 | 说明 |
|---|---|---|
| [`agent-registry-multi-agent`](./examples/agent-registry-multi-agent/README_zh.md) | Node.js + A2A + MCP + DSH | 通过注册中心发现五个受治理 Agent，并运行可观察的多 Agent 交付闭环 |
| [`agentway-cookbook`](./examples/agentway-cookbook/README_zh.md) | Kubernetes + Helm + Markdown | 在 Tencent AGS 与 TKE 上部署、运维和观测 AgentWay |
| `browser-agent` | Python + 浏览器沙箱 + LLM | 浏览器自动化 Agent |
| `custom-image-go-sdk` | Go | 自定义镜像 / 自定义工具启动 |
| `data-analysis` | Python + 代码沙箱 | 多 Context 数据分析 |
| `deployment-cookbook` | agr CLI + Markdown | Deployment、伸缩、生命周期、亲和性与长驻 Agent 工作区场景 |
| [`disk-cookbook`](./examples/disk-cookbook/README_zh.md) | Python + AGS 云 API | 沙箱存储：声明系统盘大小，以及用 AgentCBS 数据盘跨沙箱保留数据 |
| [`managed-harness-cookbook`](./examples/managed-harness-cookbook/README_zh.md) | agr CLI（preview）+ Markdown | 托管 Harness 的创建、修订与回滚、工具市场、ACP 接入、伸缩与会话持久化 |
| [`session-cookbook`](./examples/session-cookbook/README_zh.md) | Docker + Node.js + Python | 云端 Session 持久化，以及按版本区分的 DSH/pi 多实例切换参考实现 |
| `dind` | Docker + Compose + envd + Harbor + agr | 自启动 DinD 沙箱，并通过 Harbor Oracle 运行真实的 Terminal-Bench Compose 任务 |
| `envd-oci-env` | Bash + Docker + agr | envd 作为 PID 1 时保留 OCI 镜像环境变量 |
| `github-actions-sandbox` | Python + GitHub Actions + 代码沙箱 | 从 GitHub Actions 调用 AGS 评测候选代码并回收测试报告 |
| [`harbor-ags`](./examples/harbor-ags/README_zh.md) | Python + Harbor + 腾讯云 SDK | 独立 AGS Provider，通过 Image Volume 挂载 envd，支持 Dockerfile 构建、Terminal-Bench 执行和产物回收 |
| `harness-nix-volume` | Nix + 自定义镜像 + 镜像卷 | 自包含 Harness 依赖挂载 |
| `html-processing` | Python + Browser/Code 双沙箱 | HTML 协作处理 |
| `hybrid-cookbook` | Go | 最小控制面 + 数据面流程 |
| `mini-rl` | Python + 代码沙箱 | 最小 RL Tool Calling 示例 |
| `mini-swe-agent` | Python + SWE 沙箱 + LLM | 使用 AGS SWE 沙箱运行 SWE-bench 评测 |
| `mobile-use` | Python + 移动端沙箱 + Appium | Android 自动化 |
| `openclaw-cookbook` | Node.js + 自定义镜像 + COS | 基于官方镜像在 AGS 中运行 OpenClaw |
| `osworld-ags` | Python 3.10 + OSWorld overlay | 依赖重，且需要可用的 OSWorld 工具 |
| `osworld-custom-image` | Python SDK + Docker | OSWorld 桌面预览与自动快照自定义镜像 |
| `shop-assistant` | Python + 浏览器沙箱 | 搜索 / 加购演示 |
| `waa-ags` | Python + Windows 沙箱 + LLM | 通过 overlay 在 AGS 上运行 Windows Agent Arena |

详见 `examples/README_zh.md`，其中包含各示例的使用说明与推荐阅读顺序。

## 已迁至 AGC Cookbook

- [`dsh-awv-pelican`](https://github.com/TencentCloudAgentRuntime/agc-cookbook/blob/main/examples/dsh-awv-pelican/README_zh.md)演示多个 DeepSeek Harness Agent 共享一个 AWV 工作区。
- [Agent 集群 Pod 启动性能测试](https://github.com/TencentCloudAgentRuntime/agc-cookbook/blob/main/benchmarks/agent-cluster/performance-test-sop.md)提供 Cube Pod 启动耗时与成功率测试。

## Agent Skill

官方维护的 AGS Agent Skill（**`tencent-ags`**）位于 [`TencentCloudAgentRuntime/ags-cli`](https://github.com/TencentCloudAgentRuntime/ags-cli/tree/main/skills/tencent-ags)。

通过 `skills` CLI 全局安装或更新（如需安装到当前项目，去掉 `-g` 即可）：

```bash
npx skills add TencentCloudAgentRuntime/ags-cli -g --skill tencent-ags
npx skills update tencent-ags -g
```

如果此前曾从本仓库安装过旧版 `ags` Skill，请按对应作用域移除（全局：`npx skills remove -g ags`；项目级：`npx skills remove ags`）。

如需直接阅读完整的 AGS 官方中文 Markdown 文档（无需腾讯云凭证，开发者与 Coding Agent 均可直读），请访问官方文档镜像索引：<https://dl.tencentags.com/agr-docs/zh/llms.txt>。

## 重要 DX 说明

- Python 示例优先使用 `uv sync` + `uv run ...`
- 不要假设根 README 中的默认值适用于所有示例；请始终以具体 example 的 README 和 `.env.example` 为准
- AGS 域名具有地域属性；请显式设置 `E2B_DOMAIN` 为你要使用的地域域名
- 某些示例依赖你账号中已预先创建的 AGS 工具 / 模板

## 贡献

见 [CONTRIBUTING.md](./CONTRIBUTING.md)。

## 许可证

本项目采用 Apache 2.0，详见 [LICENSE-Agent Sandbox Cookbook.txt](./LICENSE-Agent%20Sandbox%20Cookbook.txt)。
