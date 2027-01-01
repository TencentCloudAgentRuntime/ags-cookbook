# Examples

本目录包含可运行的 AGS 示例。每个示例都保留自己的 README 和 Makefile，方便你进入单个目录后沿着一条本地路径完成安装与运行。

## 如何选择示例

### 入门

- `mini-rl` —— 最小代码沙箱 tool-calling 流程
- `hybrid-cookbook` —— 最小 Go 控制面 + 数据面流程
- `html-processing` —— 双沙箱协作，输出结果直观

### 进阶

- [`agent-registry-multi-agent`](./agent-registry-multi-agent/README_zh.md) —— 通过注册中心发现五个受治理的 A2A Agent，并由 DeepSeek Harness 调用
- [`agentway-cookbook`](./agentway-cookbook/README_zh.md) —— 面向 Tencent AGS 与 TKE 场景部署、运维和观测 AgentWay
- `browser-agent` —— 基于 OpenAI-compatible LLM 的浏览器自动化 Agent
- `local-service-tunnel` —— custom 沙箱内 workload 通过用户侧 WebSocket tunnel 访问本地或内网服务
- `data-analysis` —— 多 Context 数据工作流，生成多个产物
- `deployment-cookbook` —— 使用 `agr` 管理 Deployment，从 httpbin 基础到长驻 Agent 工作区
- [`disk-cookbook`](./disk-cookbook/README_zh.md) —— 沙箱存储：声明系统盘大小，以及用 AgentCBS 数据盘跨沙箱保留数据
- [`managed-harness-cookbook`](./managed-harness-cookbook/README_zh.md) —— 使用 `agr` 创建、发布、回滚、连接并伸缩平台托管的 Agent Harness（preview）
- [`session-cookbook`](./session-cookbook/README_zh.md) —— 云端 Session 持久化，以及按版本区分的 DSH/pi 多实例切换参考实现
- `dind` —— 自启动 Docker-in-Docker Tool，并通过 Harbor Oracle 运行真实的 Terminal-Bench Compose 任务
- `envd-oci-env` —— envd 作为 PID 1 时保留 OCI 镜像环境变量
- `github-actions-sandbox` —— 从 GitHub Actions 调用 AGS 评测候选代码并回收测试报告
- [`harbor-ags`](./harbor-ags/README_zh.md) —— 面向 AGS 的独立 Harbor 自定义沙箱 Provider，使用腾讯云 SDK 与只读 envd 镜像卷
- `harness-nix-volume` —— 用 Nix 打包自包含 Harness 运行时，并挂载到自定义主镜像
- `mini-swe-agent` —— 基于 AGS SWE Sandbox 和 SWE-ReX runtime 运行 SWE-bench 评测
- `mobile-use` —— 在 AGS 中运行 Android / Appium 自动化
- `openclaw-cookbook` —— 基于官方镜像在 AGS 中运行 OpenClaw，含本地管理界面与 COS 持久化
- `osworld-custom-image` —— 打开 OSWorld 桌面，构建自定义 OCI 镜像并通过自动快照使用
- `shop-assistant` —— 浏览器购物流程自动化，支持无 Cookie 的 guest 模式
- `custom-image-go-sdk` —— Go 中的自定义镜像启动与数据面执行

### 重型 / 外部依赖

- `osworld-ags` —— 上游 OSWorld 的 overlay；需要额外 checkout、Python 3.12.12，以及可用的 OSWorld-compatible AGS 工具
- `waa-ags` —— 上游 Windows Agent Arena 的 overlay；需要额外 checkout、WAA 兼容的 AGS sandbox 模板，以及 OpenAI 兼容的模型接入点

## 共享本地约定

在条件允许时，每个示例都尽量提供：

- `make setup`：依赖准备
- `make run`：主要本地执行路径
- `README.md`：写明前置条件、环境变量、运行步骤和预期结果

某些依赖较重或基于外部 overlay 的示例会是例外，但也应该在 README 中提供一条明确的主路径。

## 示例列表

| 示例 | 分类 | 主要技术栈 | 主命令 | 说明 |
|---|---|---|---|---|
| [`agent-registry-multi-agent`](./agent-registry-multi-agent/README_zh.md) | 进阶 | Node.js + A2A + MCP + DSH | `make run` 后执行 `make register` | 包含注册中心发现与协作视图 DSH 插件源码 |
| [`agentway-cookbook`](./agentway-cookbook/README_zh.md) | 进阶 | Kubernetes + Helm + Markdown | `make run` | AgentWay 在 Tencent AGS 与 TKE 上的场景化操作手册 |
| `browser-agent` | 进阶 | Python + 浏览器沙箱 + LLM | `make run` | 需要 OpenAI-compatible LLM backend 环境变量 |
| `local-service-tunnel` | 进阶 | Go/Python + custom 沙箱 + 镜像卷 | `make run` | 服务凭据留在本地，沙箱 workload 流量经用户侧 WebSocket tunnel 转发 |
| `custom-image-go-sdk` | 进阶 | Go | `make run` | 依赖 AGS 账号中的自定义工具 / 镜像配置 |
| `data-analysis` | 进阶 | Python + 代码沙箱 | `make run` | 会生成多种图表与报告文件 |
| `deployment-cookbook` | 进阶 | agr CLI + Markdown | 按场景 README 操作 | 涵盖部署、伸缩、生命周期、亲和性与长驻 Agent 工作区 |
| [`disk-cookbook`](./disk-cookbook/README_zh.md) | 进阶 | Python + AGS 云 API | 按 `system-disk` 或 `agentcbs-volume` 的 README 操作 | 系统盘：创建工具时声明、启动沙箱时覆盖；数据盘：通过存储模板挂载 AgentCBS 持久化磁盘 |
| [`managed-harness-cookbook`](./managed-harness-cookbook/README_zh.md) | 进阶 | agr CLI（preview）+ Markdown | 按场景 README 操作 | 涵盖 Harness 创建、修订与回滚、工具市场、ACP 接入、伸缩与会话持久化；需要 VPC 子网和 TokenHub API Key |
| [`session-cookbook`](./session-cookbook/README_zh.md) | 进阶 | Docker + Node.js + Python | 按框架 README 操作 | 云端 Session 持久化，以及按版本区分的 DSH/pi 多实例切换参考实现 |
| `dind` | 进阶 | Docker + Compose + envd + Harbor + agr | `make run` | 创建 DinD Tool，并通过 Harbor Oracle 运行真实的 Terminal-Bench Compose 任务 |
| `envd-oci-env` | 进阶 | Bash + Docker + agr | `make run` | 复现并验证 envd 的 OCI 环境变量继承 |
| `github-actions-sandbox` | 进阶 | Python + GitHub Actions + 代码沙箱 | `make run` | 从 GitHub Actions 调用 AGS 评测候选代码并回收测试报告 |
| [`harbor-ags`](./harbor-ags/README_zh.md) | 进阶 | Python + Harbor + 腾讯云 SDK | `make run` | 独立 Provider，通过 Image Volume 挂载 envd，支持 Dockerfile 构建与固定版本的 Terminal-Bench 验证 |
| `harness-nix-volume` | 进阶 | Nix + 自定义镜像 + 镜像卷 | `make build-images` 后 `make run` | 将自包含 Harness 依赖挂载进主镜像 |
| `html-processing` | 入门 | Python + 浏览器/代码双沙箱 | `make run` | 适合作为双沙箱协作的直观起点 |
| `hybrid-cookbook` | 入门 | Go | `make run` | 最小 Go 集成路径 |
| `mini-rl` | 入门 | Python + 代码沙箱 | `make run` | 最小 Python 示例 |
| `mini-swe-agent` | 进阶 | Python + SWE 沙箱 + LLM | `make run` | 使用 AGS SWE Sandbox 运行 SWE-bench Verified 评测 |
| `mobile-use` | 进阶 | Python + 移动端沙箱 + Appium | `make run` | 运行时依赖较重，且流程较长 |
| `openclaw-cookbook` | 进阶 | Node.js + 自定义镜像 + COS | `make run` | 基于官方镜像在 AGS 中运行 OpenClaw；含本地管理界面 |
| `osworld-ags` | 重型 | Python 3.12.12 + OSWorld overlay | `make setup` 后 `make run` | 需要外部 checkout 与模板 / 工具准备 |
| `osworld-custom-image` | 进阶 | Python SDK + Docker | `make quickstart` | base 桌面预览与 Claude Code 派生镜像 |
| `shop-assistant` | 进阶 | Python + 浏览器沙箱 | `make run` | 已支持无 Cookie 的 guest 模式 |
| `waa-ags` | 重型 | Python + Windows 沙箱 + LLM | `make setup` 后 `make run` | 需要额外 checkout WAA、WAA 兼容的 AGS sandbox 模板，以及 OpenAI 兼容的模型接入点 |

[`dsh-awv-pelican`](https://github.com/TencentCloudAgentRuntime/agc-cookbook/blob/main/examples/dsh-awv-pelican/README_zh.md) 已迁至 AGC Cookbook。

如需在仓库根目录调度单个示例，可执行：

```bash
make examples-list
make example-setup EXAMPLE=<name>
make example-run EXAMPLE=<name>
```
