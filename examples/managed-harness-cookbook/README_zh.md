# Managed Harness Cookbook

本目录通过可独立运行的示例介绍如何使用 `agr` 管理托管 Harness。托管 Harness 由平台提供 Agent 运行时镜像（Harness Engine），你只需选择引擎、模型、系统提示词，以及来自工具市场或私有 Registry 的 Skill、Plugin 和 MCP；平台在首次发布时自动创建 Sandbox Tool 和 Deployment，并通过 [ACP](https://agentclientprotocol.com) 对外提供对话入口。

与 [Deployment Cookbook](../deployment-cookbook/README_zh.md) 的区别：Deployment Cookbook 自己构建镜像、创建 Tool 和 Deployment；本目录不构建任何镜像，底层 Tool 和 Deployment 由 Harness 管理。

## 核心概念

| 资源 | 说明 | 命令 |
| --- | --- | --- |
| Model Provider | 一个模型服务来源（TokenHub 或 OpenAI 兼容服务）及其登记的模型。每次修改都生成一个不可变修订 | `agr model-provider`（别名 `agr mp`） |
| Harness | 可编辑的**草稿**：引擎与版本、模型、系统提示词、Skill、Plugin、MCP、Session Space | `agr harness` |
| Harness Revision | 草稿的**不可变快照**，同时固定当时每个 Model Provider 的修订。发布的对象是修订 | `agr harness revision` |
| Sandbox Tool / Deployment | 首次发布时平台自动创建的运行资源，之后的发布复用这两个资源 | `agr harness get` 可见其 ID |

一次配置变更的完整链路是：**改草稿（`update`）→ 冻结成修订（`revision create`）→ 发布（`publish`）**。发布只影响之后新建的实例，不重启已有实例，也不中断已有会话。

**发布后，新会话仍可能落到旧实例。** 验证新修订时，按 [revisions](./revisions/README_zh.md#3-冻结并发布修订-2) 删除旧实例，再发送 prompt。只换一个 SessionId 不能保证使用新修订。

## 前置条件

- 已安装 **`agr` `v0.9.0` 或更新版本**，并完成凭证初始化。托管 Harness 命令（`harness`、`model-provider` 等）需要开启**运行时 preview**（见下文）。可通过一键安装脚本、[Homebrew](https://brew.sh) 或 Go 安装：

  ```bash
  curl -fsSL https://dl.tencentags.com/agr-cli/latest/install.sh | VERSION=v0.9.0 sh
  # Homebrew：
  # brew install TencentCloudAgentRuntime/tap/agr-cli
  # Go 1.25 或更新版本：
  # go install github.com/TencentCloudAgentRuntime/ags-cli/cmd/agr@v0.9.0
  ```

  自 `v0.9.0` 起，各平台只分发**单个 `agr` 可执行文件**，默认以 **stable** 模式启动。请在当前 Shell 中导出 **`AGR_UNSTABLE_PREVIEW=1`** 以启用 preview 命令。若已在 `.env` 中设置该变量，请在 Bash 或 Zsh 中执行 `set -a; source .env; set +a` 导出全部配置，再运行 `agr`。

  ```bash
  export AGR_UNSTABLE_PREVIEW=1
  agr version -o json --jq '.Data.Channel'   # 应为 preview
  agr harness --help
  agr harness web --help
  agr model-provider --help
  agr status
  agr doctor
  ```

  启用 preview 期间，文本模式命令会在 stderr 打印 `[PREVIEW]` 提示；JSON 信封中 `Meta.Channel` 为 `"preview"`。

- 在目标地域准备一个 **VPC 子网和安全组**。托管 Harness 只支持 VPC 网络；实例访问模型服务、Registry 和 MCP 需要出网能力，请确认子网所在 VPC 已配置 NAT 网关或其他公网出口。创建底层 Sandbox Tool 时可能需要分配高可用虚拟 IP（HAVIP），配额按 VPC 计算。优先选择专用或空闲 VPC。场景结束后执行 `make cleanup SCENARIO=<scenario>` 或 `python3 scripts/resources.py cleanup <scenario> --yes`，释放底层 Tool 占用的网络资源。发布失败时，请在 VPC 控制台核对 HAVIP 用量。
- 一个 **TokenHub API Key 的 ApiKeyId**（形如 `ak-...`）。Model Provider 只保存 ApiKeyId；Harness、ModelProvider 及其修订不包含密钥值。平台在发布时读取密钥，并将其作为字面值写入底层 Sandbox Tool 的 `NetworkPolicy` 请求头注入规则。有权查询该 Tool 的身份可以读取密钥，因此 Tool 的读取权限也意味着对该密钥的访问权限。

### CAM 权限参考

按照[自定义沙箱角色与权限指南](https://cloud.tencent.com/document/product/1814/129691)配置运行时角色，并按场景核对以下权限。

| 身份 | 职责与主要权限 |
| --- | --- |
| CLI 调用者 | 读写 Harness、修订和 Model Provider，对指定运行时角色拥有 `cam:PassRole`。 |
| CLI 调用者（Harness 创建者） | 创建、查询、更新和删除底层 Sandbox Tool 和 Deployment，包括 `ags:CreateSandboxTool`、`ags:CreateDeployment` 和 `ags:AcquireDeploymentToken`。查询和停止实例需 `ags:DescribeSandboxInstanceList` 和 `ags:StopSandboxInstance`。后续发布和删除仍使用创建者的身份。 |
| CLI 调用者（按场景） | Session Space 需要创建、查询和删除空间。Tool Market 需要读取 Registry 并管理凭据提供商。brain-hands 还需在广州查询 AGS API Key，使用专用密钥时需创建和删除权限。 |
| 运行时角色（`--role-arn`） | 信任策略允许服务主体 `ags.cloud.tencent.com` 执行 `sts:AssumeRole`。所有场景均需 `tokenhub:DescribeApiKey`。Tool Market 还需 `ags:DescribeRegistryRecord` 和 `ags:GetRegistryRecordFileDownloadURL`。使用 Session Space 时需具备会话读写权限，包括 `ags:CreateSession` 和 `ags:DescribeSession`。 |

`SecretMultiUser` 通过平台管理的 Workload Identity 解析指定用户和 scope 的凭据。

| CAM 错误出现的位置 | 应检查的身份 |
| --- | --- |
| CLI 查询、创建或传递角色时报权限错误 | 核对当前 CLI 调用者对目标资源的操作权限和对运行时角色的 `cam:PassRole` 权限。 |
| 平台无法代入角色、读取 TokenHub 或 Registry、访问会话 | 检查 `--role-arn` 的信任策略和角色绑定的策略。 |
| 后续发布或删除时，底层 Tool 或 Deployment 操作被拒绝 | 检查最初创建该 Harness 的身份是否仍有权管理底层资源。 |

所有示例都在 `ap-shanghai` 运行，每条命令显式指定 region。示例输出中的账号、资源 ID、时间和请求 ID 均已脱敏。

每个示例都会创建独立资源。创建命令通过 `scripts/resources.py` 调用 `agr`，提取返回的 ID，与地域、控制面 endpoint 和凭据 ID 的指纹一起保存到 `.state/<scenario>.json`；其余步骤直接使用 `agr`。完成后执行清理章节。

在本目录运行 `make run` 可列出可选场景。该命令只输出导航信息，不会创建云资源。

## 配置

辅助脚本需要 Bash 和 Python 3.9 或更新版本。Python 3.9 和 3.10 无需安装额外依赖即可从 `agr` 写入的标准 TOML 配置的 `[auth]` 节读取 SecretID。请在本目录准备一次公共配置：

```bash
make setup
```

参考 [.env.example](./.env.example) 编辑 `.env`，填写地域、角色 ARN、子网、安全组、TokenHub ApiKeyId 和唯一的名称后缀。所有场景都加载这个文件。

需要自定义控制面 endpoint 时，在 `.env` 中设置 `AGR_CLOUD_ENDPOINT`，或使用已有的 `agr` 配置；教程进行期间应保持配置一致。脚本通过 `agr config show` 读取有效 endpoint（包括 CLI 默认值），在创建资源前保存为 `CloudEndpoint`。所有步骤使用同一套凭据。辅助脚本对实际生效的腾讯云 SecretID 计算指纹，只保存指纹。创建命令拒绝单独传入 `--cloud-endpoint`、`--config`、`--secret-id`、`--secret-key` 和 `--token`。

然后检查要运行的场景：

```bash
make preflight SCENARIO=simple
```

预检会确认 `agr version -o json` 返回的 `Data.Channel` 为 `"preview"`，并检查必填配置、托管 Harness 相关 CLI 命令、按场景的 `agr schema` 探测（`scaling-session` 与 `brain-hands` 需要 `session.space.create`；`tool-market` 与 `brain-hands` 需要 `credential.provider.create` 与 `credential.secret.set`；`brain-hands` 需要 `apikey.create`），并运行 `agr doctor`；还会通过 `scripts/check_prereqs.py` 执行 CAM 与 VPC 检查（见下文）。`connect` 额外检查 CLI 是否包含 `harness web`，并要求安装 `curl`。缺少 `npx` 或 Node.js 22.13 及更新版本时只会警告：只有可选的 acpx 示例需要它们，仍可继续使用其他接入方式。预检不会创建云资源。如果预检失败，先修复提示的问题，再继续后续步骤。

`scripts/check_prereqs.py` 会验证 `AGR_ROLE_ARN` 格式，按场景探测调用者的 AGS 读取权限，并检查运行时角色是否存在、信任策略与绑定策略、子网剩余 IP、安全组和 VPC 的 HAVIP 配额。只读探测无法验证写权限。缺少 `cam:GetRole`、`cam:ListAttachedRolePolicies`、`cam:GetPolicy` 或 `vpc:Describe*` 权限时，预检会提示手动核验相应项目。仅当确认可复用该 VPC 的现有网关时，才设置 `PREFLIGHT_ALLOW_FULL_HAVIP=1` 以允许配额已满的 VPC 通过检查。`PREFLIGHT_SKIP_CLOUD_CHECKS=1` 可跳过直接调用 CAM 和 VPC API 的检查，仍会运行 AGS 读取探测。

创建脚本会输出 ID，供 shell 变量接收，并将其保存，供后续步骤使用。如果等待失败前服务已返回 ID，这个 ID 也会保留用于清理。当 `AGR_UNSTABLE_PREVIEW` 未设置、为空或取值为 `agr v0.9.0` 支持的任一启用值（`1`、`t`、`T`、`true`、`True`、`TRUE`）时，`scripts/resources.py` 会设置 `AGR_UNSTABLE_PREVIEW=1`，仅对 `agr` 子进程生效。如果值表示禁用或无效（如 `0`、`false`、`bogus`），脚本会在调用 `agr` 前报错退出。在新终端中直接运行 `agr` 前，可执行 `export AGR_UNSTABLE_PREVIEW=1` 或按上文加载 `.env` 来启用 preview。在已启用 preview 且 `agr` 已加入 `PATH` 的新终端中，可以这样恢复变量：

```bash
set -a
source .env
set +a
HARNESS_ID=$(python3 scripts/resources.py get simple HarnessId) && export HARNESS_ID
```

也可以脱离教程，使用已记录的地域、endpoint 和 ID 单独清理：

```bash
python3 scripts/resources.py cleanup simple --dry-run
make cleanup SCENARIO=simple
```

`make cleanup` 会加载已有的 `.env`。两个清理入口都使用已记录的 endpoint 和地域，并在调用云 API 前校验当前凭据指纹。请使用创建时的 SecretID。若轮换密钥或续签 STS 后 SecretID 变化，需要手动清理。脚本会等待删除并回查资源，中断后可以重跑。

缺少原 endpoint 或凭据指纹的旧状态文件会保留下来供手动恢复。使用文件中记录的 ID，核实创建时的账号、地域和 endpoint，用原账号的 `agr` 删除并回查资源。确认资源已不存在后再归档状态文件。

如果网络中断导致创建结果未知，先按 `Pending` 中记录的资源名称，在已记录的 endpoint 上用 `agr list/get` 核实，手动完成这部分清理后再移除状态文件。不要直接重试结果未知的创建。

## 示例

| 示例 | 说明 |
| --- | --- |
| [simple](./simple/README_zh.md) | 登记 TokenHub 模型，创建 Harness 并等待首个修订发布，检查 ACP 入口，对话一次，最后清理全部资源。 |
| [revisions](./revisions/README_zh.md) | 修改草稿、比较差异、发布新修订、回滚到旧修订；更新 Model Provider 后通过新修订生效，并观察发布失败时线上修订不受影响。 |
| [connect](./connect/README_zh.md) | DSH Harness 的五种接入方式：`prompt` 多轮对话、`acp` 接入编辑器、`proxy` 本地代理、`endpoint` 获取真实 ACP 地址、`web` 打开原生浏览器控制台，并用 `curl` 走一遍 ACP Streamable HTTP。 |
| [tool-market](./tool-market/README_zh.md) | 从工具市场浏览并添加官方 MCP、Skill 和 Plugin：无需凭据的 MCP、使用托管凭据的 MCP、固定版本与升级，以及引用工具市场时的全部限制。 |
| [scaling-session](./scaling-session/README_zh.md) | 通过初始化配置设置资源规格、按需启动和空闲策略；用 Session Space 让会话跨实例保留，并说明哪些底层配置可以直接用 Deployment 命令调整。 |
| [brain-hands](./brain-hands/README_zh.md) | 用两个官方 MCP 服务搭建编码 Agent：Brain 用托管 PAT 读取 GitHub 并创建 Draft PR，Hands 在隔离的 `ags-code` 沙箱中克隆、编辑并运行 `python3 -m unittest`，沙箱永远拿不到 PAT。 |

每个场景目录中的 `README.md` 是英文版，`README_zh.md` 是中文版。

## 给 Agent 和脚本的约定

- 支持 `-o json` 的命令输出统一信封：`Status`、`Data`、`Failure{Code,Kind,Message,Hint,Fix,Details}`。用 `Failure.Kind` 判断 `not_found` 等错误类别，用 `Failure.Code` 区分具体错误，不要匹配 `Message`。`harness acp` 使用 stdio 上的原始 ACP 消息，应显式加 `-o text`，包括默认输出已配置为 JSON 的情况。
- `agr harness status <harness-id> -o json --jq '.Data.Next'` 返回建议的下一条命令；没有待处理事项时为空字符串。
- `agr schema harness.create -o json` 查看参数、请求结构、变更/鉴权属性与通用失败码；`--dry-run` 打印最终请求但不发送。
- 无 TTY 时，`harness delete` 和 `model-provider delete` 不加 `--yes` 会立即返回 `CONFIRMATION_REQUIRED`，不会挂起等待输入。
- `harness create` 和 `model-provider create` 不幂等，CLI 也不会自动重试。超时后先用 `agr harness list --name <name>` 核实，再决定是否重新创建。
- 接入 Session Space 后，同一个 Harness 的所有会话都使用 Harness ID 作为 UserId。应用需要记录会话归属并校验访问权限，这不会自动隔离应用里的不同用户。
- MCP 凭据引用在 Harness 配置中固定了提供商、UserId 和 scope。使用该 MCP 的所有会话共用这份凭据，切换 SessionId 不会自动换成当前应用用户的凭据。详见 [tool-market](./tool-market/README_zh.md#4-添加需要-api-key-的-mcp)。
- 应用应按 SessionId 串行发送请求。会话持久化不负责协调并发写入，不要让两个实例同时向同一个会话发送对话轮次。
