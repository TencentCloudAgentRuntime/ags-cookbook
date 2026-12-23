# Coding Agent 示例：连接 GitHub 完成一个代码任务并提交 PR

本教程用托管 Harness 搭一个像小团队一样分工的编码 Agent：**Brain**（`pi@1.3.0` + TokenHub `hy4`）接入工具市场里的两个官方 MCP 服务——**GitHub** 和 **AGS 代码执行**。Brain 通过 GitHub MCP 读取仓库和 Issue，把克隆、改代码和跑测试全部交给隔离沙箱（**Hands**），等测试通过后再用验证好的文件创建 Draft Pull Request。

这种拆分的核心是**最小权限**：GitHub 个人访问令牌（PAT）只在 Brain 调用 GitHub MCP 时由平台动态注入，永远不会进入执行仓库代码的构建沙箱。即便仓库里的 `Makefile`、安装脚本或测试代码是恶意的，也窃取不到仓库的推送权限。

完整跑通预计需要 **10 分钟左右**——Hands 沙箱已预装 `python3`、`unittest` 和 `git`，无需下载额外工具链或依赖。完成后会在你自己的 `ags-cookbook` fork 上产出一个真实 Draft PR。第 8 步会清理本场景由 `scripts/resources.py` 记录的云资源；若在第 1 步创建了专用的 `ap-guangzhou` AGS API Key，还需单独删除该密钥。动手前请先完成公共[前置条件](../README_zh.md#前置条件)和[配置](../README_zh.md#配置)，并在本场景目录下执行所有命令。示例输出中的账号、资源 ID、时间、请求 ID 和令牌均已脱敏。

## 架构

```mermaid
flowchart LR
    U["You"] --> B["Brain: pi@1.3.0 + TokenHub hy4 in ap-shanghai"]
    B -->|"mcp__github__ with managed GitHub PAT"| G["GitHub repos, issues, branches, PRs"]
    B -->|"mcp__ags_code__ with managed AGS API Key"| H["Hands: ags-code sandbox in ap-guangzhou"]
    H -->|"git clone over HTTPS, edit, build, test; no GitHub credential"| G
```

| 角色 | 运行位置 | 持有凭据 | 允许的操作 | 禁止的操作 |
| --- | --- | --- | --- | --- |
| **Brain** | 托管 Harness（`ap-shanghai`） | 托管 GitHub PAT + AGS API Key（调用 MCP 时由平台按需注入） | 规划改动，通过 `github` MCP 读文件/Issue、建分支、推文件、开 Draft PR | 在 Brain 实例本地克隆仓库、改代码或跑构建测试 |
| **Hands** | `code-interpreter-v1` 沙箱（`ap-guangzhou`，经 `ags-code` MCP 调度） | **无**（零 GitHub 凭据） | 通过 HTTPS 克隆公开仓库、改代码、使用内置 `python3 -m unittest` 运行测试并返回结果 | 读取或接收任何 GitHub 令牌；直接向 GitHub 推送代码 |

**平台强制隔离：** Hands 沙箱永远不会收到你的 GitHub PAT；平台只在 Brain 出站访问 `github` MCP 时注入令牌。**提示词层工作流分离：** [system-prompt.md](./system-prompt.md) 经 `--system-prompt @system-prompt.md` 随 Harness 修订发布，要求 Brain 把克隆、改代码和测试交给 `ags-code` Hands——第 6、7 步的工具调用审计用于确认 Brain 本地内置工具未接触仓库。

动手发提示词前还需要知道：

- 所有会话共用同一 Harness 级身份和固定的 `brain-hands` MCP 凭据（`brain-hands/github` 与 `brain-hands/ags-code`），不按终端用户隔离。应用侧应记录每个 `SessionId` 的归属并自行鉴权。
- 同一 `SessionId` 同一时刻只能有一个写入方发起轮次。调用方应按 `SessionId` 串行发送请求；平台不提供会话级的服务端单写锁。

跨地域部署是有意为之：Brain 留在 `ap-shanghai`，和你的模型服务、VPC 放在一起；Hands 运行在官方 `AGS 代码执行` MCP 端点所在的 `ap-guangzhou`。

## 额外前置条件

本场景同时使用 TokenHub、Tool Market 和 Session Space。请核对[公共 CAM 权限表](../README_zh.md#cam-权限参考)。创建资源前，`preflight.sh` 会检查权限和 VPC 的 HAVIP 配额。

- **`agr` `v0.9.0` 或更新版本，且已启用 `AGR_UNSTABLE_PREVIEW=1`**（自 `v0.9.0` 起每个平台仅一个二进制；可执行 `export AGR_UNSTABLE_PREVIEW=1`，或通过 `set -a; source ../.env; set +a` 加载 `../.env`——安装方式见公共[前置条件](../README_zh.md#前置条件)）。

除公共 `.env` 之外，本场景还需要以下凭据：

- **一个已 fork `TencentCloudAgentRuntime/ags-cookbook` 的 GitHub 账号。** 你会推送分支并创建 Draft PR，因此请使用自己的 fork `<your-github-user>/ags-cookbook`；练习时不要向上游仓库提交 Pull Request。若 fork 较早，请先把 fork 的 `main` 与上游同步（在 GitHub 上点击 **Sync fork**，或运行 `gh repo sync <your-github-user>/ags-cookbook -b main`），确保 fork 的 `main` 上存在 `examples/deployment-cookbook/brain-hands-session/hands/workspace_server.py`。
- **该 fork 的 GitHub 个人访问令牌（PAT）**，具备读写仓库内容和 Pull Request 的权限。经典令牌需要 `repo` scope；细粒度令牌需要在 `<your-github-user>/ags-cookbook` 上具备 `Contents: Read and write` 和 `Pull requests: Read and write`。
- **一个可以在 `ap-guangzhou` 使用默认 `code-interpreter-v1` 沙箱工具的 AGS API Key。** 官方 `AGS 代码执行` MCP 端点运行在 `https://mcp.ap-guangzhou.tencentags.com/code`，所以密钥必须在该地域可用。
- **一个可以调用 `hy4` 的 TokenHub API Key ID（`ak-...`）。** 公共配置里的 `TOKENHUB_API_KEY_ID` 已经覆盖了它。
- **可选：GitHub CLI（`gh`）。** 第 7 步和第 8 步提供了可选的 `gh` 命令，使用前需先运行 `gh auth login`（否则 `gh` 会以状态码 `4` 退出）。所有 GitHub 检查和清理操作也都可以直接在 GitHub 网页端（`https://github.com/<your-github-user>/ags-cookbook/pulls`）完成。

AGS API Key 有两种做法：

- **复用已有密钥**：前提是你仍保存着创建时显示的一次性明文 `ApiKey`（[AGS 控制台](https://console.cloud.tencent.com/ags)和 `agr` 都只在创建时展示一次明文密钥）。
- **在第 1 步加载 `.env` 后为本教程单独创建一个密钥**，让清理阶段更清晰。动手前有两条限制值得了解：
  - 每个账号都有 API Key 配额，重复执行 `agr apikey create` 会累积占用配额。配额满时创建会返回 `LimitExceeded.APIKeyQuota`，请先用 `agr apikey list --region ap-guangzhou` 查看并删除无用密钥后再重试，或复用已有密钥。
  - `agr apikey delete <key-id> --region ap-guangzhou` **没有** `--yes` 参数，会直接删除。

## 1. 设置环境变量并运行预检

请在 `brain-hands/` 目录下执行以下所有命令（若当前仍在 `managed-harness-cookbook/`，请先执行 `cd brain-hands`），并将 `replace-with-your-github-user` 替换为拥有 `ags-cookbook` fork 的 GitHub 用户名：

```bash
set -a
source ../.env
set +a
bash ../scripts/preflight.sh brain-hands &&

export MODEL_PROVIDER_NAME="harness-bh-$HARNESS_NAME_SUFFIX" &&
export HARNESS_NAME="harness-brain-hands-$HARNESS_NAME_SUFFIX" &&
export CREDENTIAL_PROVIDER_NAME="harness-bh-secrets-$HARNESS_NAME_SUFFIX" &&
export SESSION_SPACE_NAME="harness-bh-$HARNESS_NAME_SUFFIX" &&
export GITHUB_OWNER='replace-with-your-github-user'
```

预检会校验公共配置、确认已设置 `AGR_UNSTABLE_PREVIEW=1` 且 `agr` `v0.9.0` 或更新版本提供托管 Harness 命令，并运行 `agr doctor`。它不会创建云资源，最后输出 `Preflight passed: brain-hands (ap-shanghai).`

如果手头还没有已保存的 `ap-guangzhou` 明文 AGS API Key，请**先**（已从 `.env` 加载 `HARNESS_NAME_SUFFIX`）为本教程单独创建密钥，再创建 Session Space，这样若出现 `LimitExceeded.APIKeyQuota`，不会在 `.state/brain-hands.json` 里留下已记录的 `SpaceId`：

```bash
agr apikey create --region ap-guangzhou --name "harness-bh-$HARNESS_NAME_SUFFIX"
```

把返回的一次性明文 `ApiKey` 暂留用于第 4 步的隐藏提示输入（不要写入 `.env` 或 shell 历史；若在第 4 步前会切换终端或子 shell，可先暂存到仓库外权限为 `600` 的临时文件中并在第 4 步后立即删除，避免明文丢失后需要删掉重建），并导出返回的 `KeyId`（形如 `ark-********`），方便第 8 步清理：

```bash
export AGS_API_KEY_ID='ark-replace-me'
```

创建一个 AGR Session Space，让 Harness 直接使用 AGR Session 服务而非实例内置会话。对话历史持久化在云端，即使实例重启或替换也能续接同一会话；请确认运行时角色（`--role-arn`）具备读写该 Session Space 的权限：

```bash
SESSION_SPACE_ID=$(python3 ../scripts/resources.py create brain-hands session-space \
  --name "$SESSION_SPACE_NAME") && export SESSION_SPACE_ID
```

## 2. 登记 TokenHub `hy4` 模型提供商

`hy4` 是推理模型，因此要用完整的模型描述来登记，而不是简写的 `--model` 参数：

```bash
MODEL_PROVIDER_ID=$(python3 ../scripts/resources.py create brain-hands model-provider \
  --name "$MODEL_PROVIDER_NAME" \
  --tokenhub-api-key-id "$TOKENHUB_API_KEY_ID" \
  --models '[{"ID":"hy4","Input":["TEXT"],"Reasoning":true}]') && export MODEL_PROVIDER_ID
```

读回确认。模型标签中的 `reasoning` 说明能力标记已保存：

```bash
agr model-provider get "$MODEL_PROVIDER_ID" --region "$AGR_REGION" -o text
```

```text
Model provider:  mp-********
Name:            harness-bh-****
Source:          TokenHub (ApiKeyId ak-********)
Models:          hy4[TEXT] reasoning
Tags:            -
Updated:         <masked-time>
```

## 3. 在工具市场中查找 `GitHub` 和 `AGS 代码执行`

```bash
agr harness tool list --region "$AGR_REGION" --type mcp --all
```

```text
TYPE  NAME             REFERENCE                             VERSION           AUTH      ENGINES
mcp   GitHub           MARKETPLACE/rec-********/rv-********  <version>         required  all
mcp   AGS 代码执行     MARKETPLACE/rec-********/rv-********  <version>         required  all
...
```

两个服务都需要你自己的凭据，且均已在当前地域上架（列表可能包含较多服务且顺序不固定；`--all` 可避免默认分页截断）。可将上面命令接 `| grep -E 'GitHub|AGS 代码执行'` 快速定位。上表 `REFERENCE` 列的格式为 `MARKETPLACE/<record-id>/<version-id>`——把各自中间那段 `rec-...` 填入下面两行，然后查看详情：

```bash
export GITHUB_RECORD_ID='rec-replace-me'
export AGS_CODE_RECORD_ID='rec-replace-me'

agr harness tool get "$GITHUB_RECORD_ID" --region "$AGR_REGION"
```

```text
Name:        GitHub
Type:        mcp
Reference:   MARKETPLACE/rec-********/rv-********
Version:     <version>
Publisher:   GitHub
Description: <description>
Endpoint:    https://api.githubcopilot.com/mcp/
Credentials: required (get one at https://github.com/settings/personal-access-tokens)
Header:      Authorization: Bearer {access_token}  (you must set it)
```

```bash
agr harness tool get "$AGS_CODE_RECORD_ID" --region "$AGR_REGION"
```

```text
Name:        AGS 代码执行
Type:        mcp
Reference:   MARKETPLACE/rec-********/rv-********
Version:     <version>
Publisher:   腾讯云 Agent Runtime
Description: <description>
Endpoint:    https://mcp.ap-guangzhou.tencentags.com/code
Credentials: required (get one at https://console.cloud.tencent.com/ags)
Header:      X-API-KEY: {api_key}  (you must set it)
```

`Header` 一行就是你必须补上的部分。市场声明了请求头但没有默认值，所以不带 `--mcp-header` 保存会被拒绝。

把两个固定版本引用读进 shell 变量，供后续步骤使用：

```bash
GITHUB_REF=$(agr harness tool get "$GITHUB_RECORD_ID" --region "$AGR_REGION" -o json --jq '.Data.Tool.Reference') && export GITHUB_REF
AGS_CODE_REF=$(agr harness tool get "$AGS_CODE_RECORD_ID" --region "$AGR_REGION" -o json --jq '.Data.Tool.Reference') && export AGS_CODE_REF
```

## 4. 在一个托管凭据提供商中保存两份密钥

一个 `SecretMultiUser` 提供商可以保存多组 `(user-id, scope)` 条目。本场景把两份密钥放在同一个提供商里，用户 ID 为 `brain-hands`，scope 分别是 `github` 和 `ags-code`：

```bash
CREDENTIAL_PROVIDER_ID=$(python3 ../scripts/resources.py create brain-hands credential-provider \
  --name "$CREDENTIAL_PROVIDER_NAME" \
  --type SecretMultiUser) && export CREDENTIAL_PROVIDER_ID
```

请原样保留用户 ID `brain-hands` 和两个 scope 名称。它们会出现在下面的 `--mcp-credential` 中，`scripts/resources.py cleanup brain-hands` 也用同样的组合删除这两份密钥。

保存 GitHub PAT。请在**交互式终端**运行下面命令并在隐藏提示中粘贴令牌：Bash 通过 stdin 原样传给 `agr`（不附加换行），令牌不会落入 shell 历史或进程参数列表。（如果是 Coding Agent 或非交互脚本代跑本教程，请在此暂停交由人工输入，或从受控凭据库经 `tr -d '\r\n'` 去除末尾换行后通过管道传入 `agr credential secret set ... --from-stdin`——脚本里的 `[[ ! -t 0 ]]` 会在无 TTY 时主动退出。）

```bash
bash -c '
  set +x
  if [[ ! -t 0 ]]; then
    printf "Run this command in an interactive terminal.\n" >&2
    exit 1
  fi
  unset github_pat
  IFS= read -rs -p "GitHub PAT: " github_pat || exit 1
  printf "\n" >&2
  if [[ -z "$github_pat" ]]; then
    printf "GitHub PAT is required.\n" >&2
    exit 1
  fi
  printf "%s" "$github_pat" | agr credential secret set --region "$AGR_REGION" \
    --credential-provider-id "$CREDENTIAL_PROVIDER_ID" \
    --user-id brain-hands --scope github \
    --from-stdin --overwrite-allowed
'
```

用同样的方式把 AGS API Key 保存到同一提供商的第二个 scope（粘贴此前保存的明文密钥，或第 1 步创建的一次性 `ApiKey`）：

```bash
bash -c '
  set +x
  if [[ ! -t 0 ]]; then
    printf "Run this command in an interactive terminal.\n" >&2
    exit 1
  fi
  unset ags_api_key
  IFS= read -rs -p "AGS API Key: " ags_api_key || exit 1
  printf "\n" >&2
  if [[ -z "$ags_api_key" ]]; then
    printf "AGS API Key is required.\n" >&2
    exit 1
  fi
  printf "%s" "$ags_api_key" | agr credential secret set --region "$AGR_REGION" \
    --credential-provider-id "$CREDENTIAL_PROVIDER_ID" \
    --user-id brain-hands --scope ags-code \
    --from-stdin --overwrite-allowed
'
```

确认两份条目都存在。命令只返回元数据，密钥值始终脱敏：

```bash
agr credential secret list --region "$AGR_REGION" \
  --credential-provider-id "$CREDENTIAL_PROVIDER_ID" \
  --user-ids brain-hands
```

```text
USER_ID               MASKED_SECRET   SCOPE         CREATED
brain-hands           <masked>        github        <masked-time>
brain-hands           <masked>        ags-code      <masked-time>

Total: 2
```

请确认上面列出的用户 ID 和 scope 与第 5 步 `--mcp-credential` 中的值一致（`brain-hands/github` 和 `brain-hands/ags-code`），否则运行时 MCP 调用会返回 `401`/`400`。（另外，如果配置了 `--mcp-credential` 却没有任何 `--mcp-header` 使用 `${credential}` 占位符，创建时会直接报 `UNUSED_MCP_CREDENTIAL`。）

## 5. 预览并创建 Brain-Hands Harness

先预览请求。`--dry-run` 打印最终请求体，不会创建任何资源。

模型参数始终写成 `--model "${MODEL_PROVIDER_ID}:hy4"`，要带花括号。在 `zsh`（macOS 的默认 shell）中，`"$MODEL_PROVIDER_ID:hy4"` 会被读成 `:h` 修饰符加字面量 `y4`：提供商 `mp-********` 变成 `.y4`，请求最终报 `INVALID_MODEL_REFERENCE`。

```bash
agr harness create \
  --region "$AGR_REGION" \
  --name "$HARNESS_NAME" \
  --engine pi \
  --engine-version 1.3.0 \
  --model "${MODEL_PROVIDER_ID}:hy4" \
  --session-space-id "$SESSION_SPACE_ID" \
  --system-prompt @system-prompt.md \
  --mcp "github=$GITHUB_REF" \
  --mcp "ags-code=$AGS_CODE_REF" \
  --mcp-credential "github=$CREDENTIAL_PROVIDER_ID/brain-hands/github" \
  --mcp-credential "ags-code=$CREDENTIAL_PROVIDER_ID/brain-hands/ags-code" \
  --mcp-header 'github:Authorization=Bearer ${credential}' \
  --mcp-header 'github:X-MCP-Tools=get_file_contents,create_branch,push_files,create_or_update_file,create_pull_request,list_pull_requests,pull_request_read,list_commits,list_branches,issue_read' \
  --mcp-header 'ags-code:X-API-KEY=${credential}' \
  --role-arn "$AGR_ROLE_ARN" \
  --subnet-id "$HARNESS_SUBNET_ID" \
  --security-group-id "$HARNESS_SECURITY_GROUP_ID" \
  --dry-run -o json
```

`Data.Request` 会展示 AGR Session Space、两个 MCP 服务、两个凭据引用和占位请求头（其中 `X-MCP-Tools` 按最小权限将 GitHub MCP 范围收窄为本场景所需的仓库与 PR 工具），方便你在真正发布前逐项核对：

```json
{
  "Data": {
    "Action": "CreateHarness",
    "DryRun": true,
    "Request": {
      "HarnessName": "harness-brain-hands-****",
      "HarnessEngine": "pi",
      "HarnessEngineVersion": "1.3.0",
      "DefaultModel": {"ModelProviderId": "mp-********", "Model": "hy4"},
      "ModelProviders": [{"ModelProviderId": "mp-********", "Models": ["hy4"]}],
      "SessionConfiguration": {"SessionSpaceId": "space-********-****-****-****-************"},
      "MCPServers": [
        {
          "Name": "github",
          "Source": {"Registry": {"RegistryId": "MARKETPLACE", "RecordId": "rec-********", "VersionId": "rv-********"}},
          "Credential": {"CredentialProviderId": "agc-********", "UserId": "brain-hands", "Scope": "github"},
          "Headers": [
            {"Name": "Authorization", "Value": "Bearer ${credential}"},
            {"Name": "X-MCP-Tools", "Value": "get_file_contents,create_branch,push_files,create_or_update_file,create_pull_request,list_pull_requests,pull_request_read,list_commits,list_branches,issue_read"}
          ]
        },
        {
          "Name": "ags-code",
          "Source": {"Registry": {"RegistryId": "MARKETPLACE", "RecordId": "rec-********", "VersionId": "rv-********"}},
          "Credential": {"CredentialProviderId": "agc-********", "UserId": "brain-hands", "Scope": "ags-code"},
          "Headers": [{"Name": "X-API-KEY", "Value": "${credential}"}]
        }
      ],
      "SystemPrompt": "<contents of system-prompt.md>",
      "InitializeConfiguration": {
        "SandboxTool": {
          "RoleArn": "qcs::cam::uin/************:roleName/****",
          "NetworkConfiguration": {
            "NetworkMode": "VPC",
            "VpcConfig": {"SubnetIds": ["subnet-********"], "SecurityGroupIds": ["sg-********"]}
          }
        }
      }
    }
  }
}
```

`${credential}` 必须写在单引号里，避免被 shell 展开。平台在 Brain 调用 MCP 服务时替换它，密钥值不会写进 Harness 或其修订。

创建 Harness 并等待修订 1 发布。首次发布会拉起底层的 Sandbox Tool 和 Deployment，可能需要数十秒至数分钟（如由 Agent 或脚本执行，请给足命令超时）：

```bash
HARNESS_ID=$(python3 ../scripts/resources.py create brain-hands harness \
  --name "$HARNESS_NAME" \
  --engine pi \
  --engine-version 1.3.0 \
  --model "${MODEL_PROVIDER_ID}:hy4" \
  --session-space-id "$SESSION_SPACE_ID" \
  --system-prompt @system-prompt.md \
  --mcp "github=$GITHUB_REF" \
  --mcp "ags-code=$AGS_CODE_REF" \
  --mcp-credential "github=$CREDENTIAL_PROVIDER_ID/brain-hands/github" \
  --mcp-credential "ags-code=$CREDENTIAL_PROVIDER_ID/brain-hands/ags-code" \
  --mcp-header 'github:Authorization=Bearer ${credential}' \
  --mcp-header 'github:X-MCP-Tools=get_file_contents,create_branch,push_files,create_or_update_file,create_pull_request,list_pull_requests,pull_request_read,list_commits,list_branches,issue_read' \
  --mcp-header 'ags-code:X-API-KEY=${credential}' \
  --role-arn "$AGR_ROLE_ARN" \
  --subnet-id "$HARNESS_SUBNET_ID" \
  --security-group-id "$HARNESS_SECURITY_GROUP_ID" \
  --wait) && export HARNESS_ID
```

检查已发布的修订和 ACP 端点。如果刚发布完首次执行 `--check` 时因首个实例仍在启动而短暂返回 `429`，等待几秒重试即可：

```bash
agr harness status "$HARNESS_ID" --region "$AGR_REGION"
agr harness endpoint "$HARNESS_ID" --region "$AGR_REGION" --check
```

```text
Harness:    hns-******** (harness-brain-hands-****)  ACTIVE
Live:       revision 1 (v1)  PUBLISHED  pi@1.3.0
Draft:      same as live revision
Resources:  tool=sdt-******** deployment=dpl-********
```

```text
ACP URL:      https://8080-dpl-********.ap-shanghai.agents.tencentags.com/acp
Transport:    ACP Streamable HTTP
Auth header:  X-Access-Token   (add --show-token to issue one)
Affinity:     X-Tencent-Agr-Affinity-Id   (echo the value returned in responses)
Deployment:   dpl-********
Check:        reachable in <masked>ms
Local proxy:  agr harness proxy hns-********
```

如果 `--wait` 返回 `WAIT_FAILED` 或 `WAIT_TIMEOUT`，当前 shell 里的 `$HARNESS_ID` 可能为空，但 ID 已写入 `.state/brain-hands.json`。先取回并检查修订 1：

```bash
HARNESS_ID=$(python3 ../scripts/resources.py get brain-hands HarnessId) && export HARNESS_ID
agr harness revision get "$HARNESS_ID" 1 --region "$AGR_REGION"
```

根据上面返回的修订状态处理：

- 如果修订仍处于 `PUBLISHING`（例如遇到 `WAIT_TIMEOUT`），直接执行下面的 `--wait` 命令继续等待本次发布完成（不会重复发起新发布）。
- 如果修订进入了 `PUBLISH_FAILED`，查看 `Status reason` 行；若属于无需修改已保存子网、VPC、地域或 `--role-arn` 配置的外部问题，修复后执行同一条命令重试发布：

```bash
agr harness revision publish "$HARNESS_ID" 1 --region "$AGR_REGION" --wait
```

若子网 ID、VPC、地域或 `--role-arn` 选择有误，请按第 8 步清理后，用正确的初始化参数重新创建 Harness。

## 6. 第一轮：Brain 检查，Hands 实现并测试

整个流程刻意拆成两轮，把第一轮做成**人工评审关口**：Brain 通过 `github` MCP 读取 `examples/deployment-cookbook/brain-hands-session/hands/workspace_server.py`，Hands 沙箱克隆你的 fork 并直接使用内置的 `python3` 与 `unittest` 编写运行单测（无需下载额外依赖或工具链），最后只汇报 `git status --short`、新建测试文件的完整内容以及测试输出，不会推送任何内容。确认无误后（若由 Agent 代跑，请在此暂停并将新文件与测试结果展示给用户确认），再进入第二轮发布。

第一轮通常需要**数分钟**，具体取决于 HTTPS 克隆仓库的网络速度（`--timeout 10m` 已留出充足余量；若遇 `PROMPT_TIMEOUT`，可用 `Failure.Details` 中的 `SessionId` 与 `AffinityId` 在同一会话继续，并将成功结果覆盖写入 `"$RUN_DIR/turn1.json"` 后再进入第 7 步）。先分配本次运行专属的本地目录（`RUN_DIR`），避免多个并发终端互相覆盖输出信封，再通过 stdin 发送提示词并保存 JSON 结果：

```bash
RUN_DIR=$(mktemp -d) && export RUN_DIR
agr harness prompt "$HARNESS_ID" --region "$AGR_REGION" - --timeout 10m -o json > "$RUN_DIR/turn1.json" <<PROMPT
Use the github MCP server to read examples/deployment-cookbook/brain-hands-session/hands/workspace_server.py from $GITHUB_OWNER/ags-cookbook on main.

Then use the ags-code Hands sandbox to run a sparse shallow clone of https://github.com/$GITHUB_OWNER/ags-cookbook.git into /tmp/ags-cookbook checking out only examples/deployment-cookbook/brain-hands-session/hands (git clone --depth 1 --filter=blob:none --sparse ... && git -C /tmp/ags-cookbook sparse-checkout set examples/deployment-cookbook/brain-hands-session/hands), add one focused Python standard-library unit test file examples/deployment-cookbook/brain-hands-session/hands/test_workspace_server.py covering workspace_path and the HTTP handler, and run:
cd /tmp/ags-cookbook && python3 -m unittest discover -s examples/deployment-cookbook/brain-hands-session/hands -p 'test_*.py' -v

Do not install extra packages or toolchains, and do not create a branch or a pull request yet. Report git status --short, the full content of the new test file, and the exact unittest output.
PROMPT
```

检查第一轮结果。下面这段脚本帮你核对三件事：① 执行状态与会话/亲和 ID；② 所有 `mcp__*` 调用清单，以及是否出现越权的 Brain 本地工具调用（`codemode` 只是 Harness 包在 MCP 调用外层的内置包装）；③ 打印完整回复供你在第二轮前评审新测试文件。如果该轮出错或超时，脚本会自动回退读取 `Failure.Details`：

```bash
python3 - <<'PY'
import json, os

reply = json.load(open(os.path.join(os.environ["RUN_DIR"], "turn1.json"), encoding="utf-8"))
failure = reply.get("Failure") or {}
payload = reply.get("Data") or failure.get("Details") or {}
print("Status:", reply.get("Status"), failure.get("Code", ""))
if failure.get("Message"):
    print("Message:", failure["Message"])
if failure.get("Hint"):
    print("Hint:", failure["Hint"])
print("SessionId:", payload.get("SessionId"))
print("AffinityId:", payload.get("AffinityId"))
calls = payload.get("ToolCalls") or []
for call in calls:
    title = call.get("Title") or ""
    if title.startswith("mcp__"):
        print(call.get("Status"), title)
brain_local = [
    (call.get("Status"), call.get("Title"))
    for call in calls
    if (title := call.get("Title") or "") != "codemode"
    and not title.startswith("mcp__")
]
print("Brain-local tool calls:", brain_local or "none")
print("\n--- Reply ---\n")
print(payload.get("Reply") or "")
PY
```

预期的头部和工具调用形态如下（后面紧跟包含 `git status --short`、新建测试文件内容和测试输出的完整回复）；具体调用序列取决于模型的规划：

```text
Status: succeeded
SessionId: <masked-session-id>
AffinityId: <masked-affinity-id>
completed mcp__github__get_file_contents
completed mcp__ags_code__get_sandbox
completed mcp__ags_code__set_sandbox_timeout
completed mcp__ags_code__run_command
completed mcp__ags_code__write_file
completed mcp__ags_code__run_command
completed mcp__ags_code__read_file
Brain-local tool calls: none
```

把这份列表当作本场景的安全检查：

- 所有 GitHub 读取都是 `mcp__github__*`，由 Brain 执行。
- 所有克隆、写入和测试都是 `mcp__ags_code__*`，在 `ap-guangzhou` 的沙箱中执行。
- 没有任何 Brain 本地的 `bash`、`read`、`write`、`edit` 工具调用接触仓库。

回复里还会带上 `get_sandbox` 返回的沙箱 ID 和 `unittest` 结果。一次成功的运行如下：

```text
test_health (test_workspace_server.HandlerTests.test_health) ... ok
test_read_missing_file (test_workspace_server.HandlerTests.test_read_missing_file) ... ok
test_read_rejects_traversal (test_workspace_server.HandlerTests.test_read_rejects_traversal) ... ok
test_read_without_path_query (test_workspace_server.HandlerTests.test_read_without_path_query) ... ok
test_unknown_routes_return_404 (test_workspace_server.HandlerTests.test_unknown_routes_return_404) ... ok
test_write_rejects_invalid_json (test_workspace_server.HandlerTests.test_write_rejects_invalid_json) ... ok
test_write_rejects_missing_key (test_workspace_server.HandlerTests.test_write_rejects_missing_key) ... ok
test_write_rejects_traversal (test_workspace_server.HandlerTests.test_write_rejects_traversal) ... ok
test_write_then_read_roundtrip (test_workspace_server.HandlerTests.test_write_then_read_roundtrip) ... ok
test_absolute_paths_are_rejected (test_workspace_server.WorkspacePathTests.test_absolute_paths_are_rejected) ... ok
test_parent_traversal_is_rejected (test_workspace_server.WorkspacePathTests.test_parent_traversal_is_rejected) ... ok
test_relative_paths_stay_inside_workspace (test_workspace_server.WorkspacePathTests.test_relative_paths_stay_inside_workspace) ... ok
test_symlink_escape_is_rejected (test_workspace_server.WorkspacePathTests.test_symlink_escape_is_rejected) ... ok

----------------------------------------------------------------------
Ran 13 tests in 4.551s

OK
```

上面的示例运行通过了 13 项标准库单测（具体测试条数与方法名会随模型生成的用例而异），过程中未安装任何额外依赖或工具链。Harness 从未把 GitHub 令牌发进沙箱，沙箱也只是通过 HTTPS 克隆了公开仓库。

同一个 Harness 也能处理真实的 Issue。把上面的提示词换成 Issue 链接即可：

```bash
agr harness prompt "$HARNESS_ID" --region "$AGR_REGION" --timeout 10m \
  "Read https://github.com/$GITHUB_OWNER/ags-cookbook/issues/<number> with the github MCP server, implement and test the fix in the ags-code Hands sandbox, then report the diff without pushing."
```

## 7. 第二轮：评审并通过 Brain 的 GitHub MCP 创建 Draft PR

Hands 沙箱在 MCP 调用之间约有 **600 秒**空闲窗口。若第一轮结束后人工评审超过十分钟，沙箱可能被回收，第二轮的 `read_file` 将找不到测试文件。可重新执行第一轮，或让第二轮在 Hands 中重新克隆仓库并写入已确认的测试文件后再发布。

接入 AGR Session Space 后，即使第二轮由新的 Brain 实例处理，`--session-id "$SESSION_ID"` 也能从云端恢复完整对话历史；同时传入 `--affinity-id "$AFFINITY_ID"` 可在原实例存活时优先路由回去。先提取并校验第一轮的两个 ID（下面的命令会清空旧值，如果第一轮未成功或缺少任一 ID 会直接报错退出）：

```bash
unset SESSION_ID AFFINITY_ID
TURN1_IDS=$(python3 - <<'PY'
import json, os, shlex, sys

reply = json.load(open(os.path.join(os.environ["RUN_DIR"], "turn1.json"), encoding="utf-8"))
data = reply.get("Data") or {}
if reply.get("Status") != "succeeded" or not data.get("SessionId") or not data.get("AffinityId"):
    sys.stderr.write("Turn 1 must succeed and return both SessionId and AffinityId.\n")
    sys.exit(1)
print(f"export SESSION_ID={shlex.quote(data['SessionId'])}")
print(f"export AFFINITY_ID={shlex.quote(data['AffinityId'])}")
PY
) && eval "$TURN1_IDS"
```

发送发布轮（通常耗时 **1–3 分钟**）。开头的 `test -n` 会在 `RUN_DIR` 或任一 ID 为空时拒绝执行，防止 `agr` 在空 `--session-id` 下静默新开会话。这一轮先从 Hands 读回刚验证通过的文件内容，再只用 `github` MCP 建分支、推文件并创建 Draft PR：

```bash
test -n "${RUN_DIR:-}" && test -n "${SESSION_ID:-}" && test -n "${AFFINITY_ID:-}" &&
agr harness prompt "$HARNESS_ID" --region "$AGR_REGION" - \
  --session-id "$SESSION_ID" --affinity-id "$AFFINITY_ID" \
  --timeout 10m -o json > "$RUN_DIR/turn2.json" <<PROMPT
Read the exact verified file /tmp/ags-cookbook/examples/deployment-cookbook/brain-hands-session/hands/test_workspace_server.py back from the ags-code Hands sandbox with read_file.

Then use only the github MCP server to create branch test/brain-hands-$HARNESS_NAME_SUFFIX from main in $GITHUB_OWNER/ags-cookbook, push that exact file, and open a Draft pull request against main in $GITHUB_OWNER/ags-cookbook. Use the title "test(brain-hands): add unit tests for workspace_server" and a body that names the file, the unittest command from Hands, and the test result.

Report the branch name, commit SHA, and pull request URL.
PROMPT
```

像审核同事的 PR 一样验收：核对 draft 标记、base 分支、唯一改动文件以及 CI 检查状态。下面脚本帮你查三件事——执行状态、MCP 与 Brain 本地工具调用顺序、以及回复末尾 1,200 字符（触发 `PROMPT_TIMEOUT` 时自动回退读取 `Failure.Details`，保留已完成的部分工具调用）：

```bash
python3 - <<'PY'
import json, os

reply = json.load(open(os.path.join(os.environ["RUN_DIR"], "turn2.json"), encoding="utf-8"))
failure = reply.get("Failure") or {}
payload = reply.get("Data") or failure.get("Details") or {}
print("Status:", reply.get("Status"), failure.get("Code", ""))
if failure.get("Message"):
    print("Message:", failure["Message"])
if failure.get("Hint"):
    print("Hint:", failure["Hint"])
calls = payload.get("ToolCalls") or []
for call in calls:
    title = call.get("Title") or ""
    if title.startswith("mcp__"):
        print(call.get("Status"), title)
brain_local = [
    (call.get("Status"), call.get("Title"))
    for call in calls
    if (title := call.get("Title") or "") != "codemode"
    and not title.startswith("mcp__")
]
print("Brain-local tool calls:", brain_local or "none")
print("\n--- Reply (tail) ---\n")
print((payload.get("Reply") or "")[-1200:])
PY
```

预期的 `mcp__` 序列是：`mcp__ags_code__read_file`，随后 `mcp__github__create_branch`、`mcp__github__push_files` 和 `mcp__github__create_pull_request`，且 `Brain-local tool calls: none`。模型在核对结果时，也可能出现 `mcp__github__pull_request_read` 或 `mcp__github__list_pull_requests`。

最终回复会包含分支名、commit SHA，以及形如 `https://github.com/<your-github-user>/ags-cookbook/pull/<number>` 的链接，并且 `draft: true`。如果较长的回复或恢复轮把 PR 链接放在了末尾 1,200 字符之前，可以打印完整的 `payload.get("Reply")`，或直接按分支 `test/brain-hands-$HARNESS_NAME_SUFFIX` 到 GitHub 网页端（`https://github.com/<your-github-user>/ags-cookbook/pulls`）查找；如果安装并登录了 GitHub CLI（`gh auth login`），也可以在终端核对元数据、改动文件和 CI 检查状态：

```bash
gh pr view "test/brain-hands-$HARNESS_NAME_SUFFIX" --repo "$GITHUB_OWNER/ags-cookbook" \
  --json number,isDraft,state,headRefName,baseRefName,url,files,statusCheckRollup
```

恢复时要幂等，避免重复创建。`agr harness prompt` 从不重发未完成的轮次：`PROMPT_TIMEOUT` 意味着这一轮结果未知，此时 `Data` 为 `null`，部分 `ToolCalls` 和 `Reply` 会保存在 `Failure.Details` 下（上面的检查脚本已经读取它）。重试之前，先查看这些部分工具调用，并到 GitHub 网页端（fork 仓库的 `Branches` 和 `Pull requests` 页签）或通过已登录的 `gh` CLI 核实：

```bash
gh pr list --repo "$GITHUB_OWNER/ags-cookbook" --head "test/brain-hands-$HARNESS_NAME_SUFFIX" --json number,url,isDraft
gh api "repos/$GITHUB_OWNER/ags-cookbook/branches/test/brain-hands-$HARNESS_NAME_SUFFIX" --jq .name
```

如果分支或 PR 已存在，就在同一会话里继续，只让它补齐缺失的步骤；不要新起一轮重复推送。GitHub MCP 服务返回瞬时 HTTP `502` 时同理：先列举，再重试一次，并确认没有创建重复的 PR。

## 8. 清理资源

```bash
python3 ../scripts/resources.py cleanup brain-hands --yes
```

脚本从 `.state/` 读取 ID、地域和端点，依次删除 Harness、Deployment、仍在运行的实例、Sandbox Tool、Model Provider、AGR Session Space（及其中的会话）、两份托管密钥（`brain-hands/github` 和 `brain-hands/ags-code`），最后把 Credential Provider 设为 `DISABLED` 并删除。它会等待删除完成、回查结果，中断后可以重跑。它**不会**删除第 1 步在 `ap-guangzhou` 创建的 AGS API Key——该密钥未写入 `.state/brain-hands.json`，因此 `make cleanup SCENARIO=brain-hands` 不会删掉它。

如果在第 1 步中为本教程单独创建了 AGS API Key，请在仍记得 `AGS_API_KEY_ID` 时单独删除。该命令没有 `--yes` 参数：

```bash
test -n "${AGS_API_KEY_ID:-}" && agr apikey delete "$AGS_API_KEY_ID" --region ap-guangzhou
```

若换了新终端、丢失 `AGS_API_KEY_ID`，可在 `ap-guangzhou` 列出密钥，找到名为 `harness-bh-$HARNESS_NAME_SUFFIX` 的那条，导出其 `KeyId` 后再执行上面的删除命令：

```bash
agr apikey list --region ap-guangzhou
export AGS_API_KEY_ID='ark-replace-me'
test -n "${AGS_API_KEY_ID:-}" && agr apikey delete "$AGS_API_KEY_ID" --region ap-guangzhou
```

然后整理 GitHub：不再需要时，在 GitHub 网页端关闭 Draft PR 并删除 fork 上的测试分支，或使用已登录的 `gh` CLI（`gh auth login`）：

```bash
gh pr close --repo "$GITHUB_OWNER/ags-cookbook" "test/brain-hands-$HARNESS_NAME_SUFFIX" --delete-branch
```

`ap-guangzhou` 中的 Hands 沙箱无需手动清理：它会在空闲超时后自动停止，上面的工作流已通过 `set_sandbox_timeout` 将超时设为 600 秒。

如需顺手清理本地保存 `turn1.json` 和 `turn2.json` 的运行目录：

```bash
test -n "${RUN_DIR:-}" && rm -rf "$RUN_DIR"
```

## 常见问题

| 现象 | 原因与处理 |
| --- | --- |
| 创建 Harness 时报 `INVALID_MODEL_REFERENCE` | `zsh` 把 `"$MODEL_PROVIDER_ID:hy4"` 中的 `:h` 当作修饰符，结果只剩 `.y4`。写成 `"${MODEL_PROVIDER_ID}:hy4"` |
| 创建 AGS API Key 时报 `LimitExceeded.APIKeyQuota` | 账号密钥配额已满。复用已有密钥，或用 `agr apikey delete <key-id> --region ap-guangzhou` 删除无用密钥 |
| `ags-code` 的 `run_command` 在仓库克隆或耗时构建时触发约 60 秒请求上限 | 仅需单个子目录时改用稀疏浅克隆（`--depth 1 --filter=blob:none --sparse`）；由于跨区 HTTPS 克隆或构建仍可能超过 60 秒，先调用 `set_sandbox_timeout`，再在沙箱内后台执行（输出写入日志文件）并轮询直至完成 |
| 刚发布完执行 `agr harness endpoint --check` 返回 `429` | 首个实例仍在冷启动，等待几秒后重试 `--check` 即可 |
| 第二轮 `PROMPT_TIMEOUT`，或 GitHub MCP 瞬时 `502` | `agr harness prompt` 从不重发轮次，被取消的轮次也可能已经完成。重试前先检查 GitHub 上已有的分支和 Pull Request，然后只让它补齐缺失步骤 |
| 调用模型或 MCP 服务时报 `502 credential_resolution_failed` | 平台未能解析或注入托管凭据。请检查凭据提供商状态、对应 user ID 与 scope 是否存在，以及 VPC 子网是否具备公网出口（NAT 网关与安全组出站规则）。若仍报错，请携带 Harness ID 与 RequestId 联系腾讯云技术支持 |
| GitHub MCP 返回 `401`，或 AGS Code MCP 返回 `400`/`401` | 令牌无效、末尾带换行符或权限不足，或者 `--mcp-credential` 中的用户 ID 与 scope 和 `agr credential secret set` 不一致（二者都必须是 `brain-hands/github` 和 `brain-hands/ags-code`）。非交互管道传入时请先用 `tr -d '\r\n'` 去掉换行 |
| 修正 Token 后再次执行 `credential secret set` 被拒绝 | 在第 4 步两条 `agr credential secret set` 命令上添加 `--overwrite-allowed` |
| 第二轮 `read_file` 找不到测试文件 | 自第一轮结束起 Hands 空闲超过约 600 秒，沙箱已被回收。重新执行第一轮，或让第二轮在 Hands 中重新克隆并写入已确认的测试文件 |
| 会话中 GitHub MCP 未暴露可调用工具 | 确认已按第 5 步配置 `--mcp-header 'github:X-MCP-Tools=...'`，显式声明本场景所需的 GitHub MCP 工具集合 |
| 发布时出现 `ResourceInsufficient.HAVIPQuota` | ① 先按第 8 步清理失败的 Harness；`harness update` 无法修改 VPC 或子网。② 换用 HAVIP 配额有余量的 VPC、清理闲置 Sandbox Tool，或在 VPC 控制台申请提高 HAVIP 配额。③ 重新创建 Harness。 |
