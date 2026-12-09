# Brain-Hands：把 GitHub 凭据隔离在构建沙箱之外的编码 Agent

本教程创建一个托管 Harness，让它像一个小型软件团队那样工作。**Brain** 就是 Harness 本身（`pi@1.3.0` 搭配 TokenHub `hy4` 模型），它通过工具市场中的两个官方 MCP 服务调用外部世界：**GitHub** 和 **AGS 代码执行**。Brain 用 GitHub MCP 服务读取仓库和 Issue，把所有克隆、编辑、构建和测试交给隔离的代码沙箱，最后用验证过的文件创建 Draft Pull Request。

这样拆分的目的在于最小权限。GitHub 个人访问令牌只由 Brain 呈现给 GitHub MCP 端点；运行不可信仓库代码的构建沙箱永远拿不到它，因此恶意的 `Makefile`、`go:generate` 步骤或测试脚本无法窃取一个有推送权限的凭据。

开始前，请完成公共[前置条件](../README_zh.md#前置条件)和[配置](../README_zh.md#配置)。所有命令都在本场景目录下执行。示例输出中的账号、资源 ID、时间、请求 ID 和令牌均已脱敏。

## 架构

```mermaid
flowchart LR
    U["You"] --> B["Brain: pi@1.3.0 + TokenHub hy4 in ap-chongqing"]
    B -->|"mcp__github__ with managed GitHub PAT"| G["GitHub repos, issues, branches, PRs"]
    B -->|"mcp__ags_code__ with managed AGS API Key"| H["Hands: ags-code sandbox in ap-guangzhou"]
    H -->|"git clone over HTTPS, edit, build, test; no GitHub credential"| G
```

**Brain** 负责规划改动，通过 `https://api.githubcopilot.com/mcp/` 上的 `github` MCP 读取仓库文件和 Issue，创建分支，推送验证过的确切字节，并创建 Draft Pull Request。它从不在自己的实例上克隆仓库、编辑文件或运行构建。

**Hands** 通过 `https://mcp.ap-guangzhou.tencentags.com/code` 上的 `ags-code` MCP 接收克隆、编辑和测试指令，该服务在 `ap-guangzhou` 启动隔离的 `code-interpreter-v1` 沙箱。它在沙箱内执行 `git clone`、应用改动、安装 Go、运行 `go test -v`，然后把文件内容和测试输出返回给 Brain。Hands 不持有任何 GitHub 凭据：即使沙箱内的代码有恶意，也读不到 PAT，因为平台只会把 PAT 注入到 Brain 发往 GitHub MCP 服务的出站请求中。

这种分工不是让模型临场把握的约定，而是写在 [system-prompt.md](./system-prompt.md) 里的 Harness 系统提示词，通过 `--system-prompt @system-prompt.md` 上传：Brain 必须用 `github` MCP 完成所有 GitHub 操作，必须把所有 shell、文件和测试动作交给 `ags-code`，并且绝不能把任何令牌放进沙箱。提示词随 Harness 修订一起发布，因此这个 Harness 的每个会话启动时都带着同样的规则。

两个地域的划分是有意为之：Harness 在 `ap-chongqing` 与你的模型和 VPC 放在一起；代码沙箱放在官方 AGS 代码执行端点提供服务的地域。

## 额外前置条件

除公共 `.env` 之外，本场景还需要以下凭据：

- **一个已 fork `TencentCloudAgentRuntime/ags-cli` 的 GitHub 账号。** 你会推送分支并创建 Draft PR，因此请使用自己的 fork `<your-github-user>/ags-cli`；练习时不要向上游仓库提交 Pull Request。
- **该 fork 的 GitHub 个人访问令牌（PAT）**，具备读写仓库内容和 Pull Request 的权限。经典令牌需要 `repo` scope；细粒度令牌需要在 `<your-github-user>/ags-cli` 上具备 `Contents: Read and write` 和 `Pull requests: Read and write`。
- **一个可以在 `ap-guangzhou` 使用默认 `code-interpreter-v1` 沙箱工具的 AGS API Key。** 官方 `AGS 代码执行` MCP 端点运行在 `https://mcp.ap-guangzhou.tencentags.com/code`，所以密钥必须在该地域可用。
- **一个可以调用 `hy4` 的 TokenHub API Key ID（`ak-...`）。** 公共配置里的 `TOKENHUB_API_KEY_ID` 已经覆盖了它。
- **可选：GitHub CLI（`gh`）。** 第 7 步和第 8 步提供了可选的 `gh` 命令，使用前需先运行 `gh auth login`（否则 `gh` 会以状态码 `4` 退出）。所有 GitHub 检查和清理操作也都可以直接在 GitHub 网页端（`https://github.com/<your-github-user>/ags-cli/pulls`）完成。

AGS API Key 有两种做法：

- **复用已有密钥**：前提是你仍保存着创建时显示的一次性明文 `ApiKey`（[AGS 控制台](https://console.cloud.tencent.com/ags)和 `agr` 都只在创建时展示一次明文密钥）。
- **在第 1 步加载 `.env` 后创建专用临时密钥**，让清理阶段更清晰。动手前有两条限制值得了解：
  - 每个账号都有 API Key 配额。配额满时创建会返回 `LimitExceeded.APIKeyQuota`。请删除无用密钥，或复用已有密钥。
  - `agr apikey delete <key-id> --region ap-guangzhou` **没有** `--yes` 参数，会直接删除。

## 1. 设置环境变量并运行预检

```bash
set -a
source ../.env
set +a
bash ../scripts/preflight.sh brain-hands &&

export MODEL_PROVIDER_NAME="harness-bh-$HARNESS_NAME_SUFFIX" &&
export HARNESS_NAME="harness-brain-hands-$HARNESS_NAME_SUFFIX" &&
export CREDENTIAL_PROVIDER_NAME="harness-bh-secrets-$HARNESS_NAME_SUFFIX" &&
export GITHUB_OWNER='replace-with-your-github-user'
```

预检会校验公共配置、确认 CLI 是包含托管 Harness 命令的 preview 构建，并运行 `agr doctor`。它不会创建云资源，最后输出 `Preflight passed: brain-hands (ap-chongqing).`

如果手头还没有已保存的 `ap-guangzhou` 明文 AGS API Key，现在（已从 `.env` 加载 `HARNESS_NAME_SUFFIX`）创建一个专用临时密钥：

```bash
agr apikey create --region ap-guangzhou --name "harness-bh-$HARNESS_NAME_SUFFIX"
```

把返回的一次性明文 `ApiKey` 暂留用于第 4 步的隐藏提示输入（不要写入 `.env` 或 shell 历史），并导出返回的 `KeyId`（形如 `ark-********`），方便第 8 步清理：

```bash
export AGS_API_KEY_ID='ark-replace-me'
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
agr harness tool list --region "$AGR_REGION" --type mcp
```

```text
TYPE  NAME             REFERENCE                             VERSION           AUTH      ENGINES
mcp   GitHub           MARKETPLACE/rec-********/rv-********  <version>         required  all
mcp   AGS 代码执行     MARKETPLACE/rec-********/rv-********  <version>         required  all
...
```

两个服务都需要你自己的凭据，并且都已在该地域的工具市场上架。分别查看详情；把 `rec-replace-me` 换成上表中的 Record ID：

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

保存 GitHub PAT。请在交互式终端运行这段命令，在隐藏输入的提示中粘贴令牌：Bash 通过 stdin 把原值传给 `agr`，不附加换行，因此令牌不会进入 shell 历史或进程参数列表。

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
    --from-stdin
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
    --from-stdin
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
  --system-prompt @system-prompt.md \
  --mcp "github=$GITHUB_REF" \
  --mcp "ags-code=$AGS_CODE_REF" \
  --mcp-credential "github=$CREDENTIAL_PROVIDER_ID/brain-hands/github" \
  --mcp-credential "ags-code=$CREDENTIAL_PROVIDER_ID/brain-hands/ags-code" \
  --mcp-header 'github:Authorization=Bearer ${credential}' \
  --mcp-header 'ags-code:X-API-KEY=${credential}' \
  --role-arn "$AGR_ROLE_ARN" \
  --subnet-id "$HARNESS_SUBNET_ID" \
  --security-group-id "$HARNESS_SECURITY_GROUP_ID" \
  --dry-run -o json
```

`Data.Request` 会展示两个 MCP 服务、两个凭据引用和占位请求头，方便你在真正发布前逐项核对：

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
      "MCPServers": [
        {
          "Name": "github",
          "Source": {"Registry": {"RegistryId": "MARKETPLACE", "RecordId": "rec-********", "VersionId": "rv-********"}},
          "Credential": {"CredentialProviderId": "agc-********", "UserId": "brain-hands", "Scope": "github"},
          "Headers": [{"Name": "Authorization", "Value": "Bearer ${credential}"}]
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

创建 Harness 并等待修订 1。发布会创建 Sandbox Tool 和 Deployment，通常需要几分钟：

```bash
HARNESS_ID=$(python3 ../scripts/resources.py create brain-hands harness \
  --name "$HARNESS_NAME" \
  --engine pi \
  --engine-version 1.3.0 \
  --model "${MODEL_PROVIDER_ID}:hy4" \
  --system-prompt @system-prompt.md \
  --mcp "github=$GITHUB_REF" \
  --mcp "ags-code=$AGS_CODE_REF" \
  --mcp-credential "github=$CREDENTIAL_PROVIDER_ID/brain-hands/github" \
  --mcp-credential "ags-code=$CREDENTIAL_PROVIDER_ID/brain-hands/ags-code" \
  --mcp-header 'github:Authorization=Bearer ${credential}' \
  --mcp-header 'ags-code:X-API-KEY=${credential}' \
  --role-arn "$AGR_ROLE_ARN" \
  --subnet-id "$HARNESS_SUBNET_ID" \
  --security-group-id "$HARNESS_SECURITY_GROUP_ID" \
  --wait) && export HARNESS_ID
```

检查已发布的修订和 ACP 端点：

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
ACP URL:      https://8080-dpl-********.ap-chongqing.agents.tencentags.com/acp
Transport:    ACP Streamable HTTP
Auth header:  X-Access-Token   (add --show-token to issue one)
Affinity:     X-Tencent-Agr-Affinity-Id   (echo the value returned in responses)
Deployment:   dpl-********
Check:        reachable in <masked>ms
Local proxy:  agr harness proxy hns-********
```

## 6. 第一轮：Brain 检查，Hands 实现并测试

工作流刻意分为两轮。第一轮是一个评审关口：Brain 通过 `github` MCP 读取仓库，Hands 沙箱完成克隆、编辑、安装 Go 并运行测试，Harness 报告 `git status --short`、新建测试文件的完整内容以及测试输出，但不推送任何内容。你评审完新文件和测试结果后，再由第二轮发布。

第一轮需要几分钟，因为它要在全新的沙箱中安装 Go 工具链并预热模块缓存。先为本次运行分配独立临时目录（`RUN_DIR`），避免并发终端互相覆盖输出信封，再通过 stdin 发送提示词并保存 JSON 结果：

```bash
RUN_DIR=$(mktemp -d) && export RUN_DIR
agr harness prompt "$HARNESS_ID" --region "$AGR_REGION" - --timeout 10m -o json > "$RUN_DIR/turn1.json" <<PROMPT
Use the github MCP server to read internal/cli/examples.go from $GITHUB_OWNER/ags-cli on main.

Then use the ags-code Hands sandbox to shallow-clone https://github.com/$GITHUB_OWNER/ags-cli.git into /tmp/ags-cli, add one focused package-cli unit test file for the example helpers, install Go 1.25 into /tmp/go if go is missing, and run:
cd /tmp/ags-cli && PATH=/tmp/go/bin:\$PATH GOPROXY=https://goproxy.cn,direct go test -v ./internal/cli -run 'TestExample'

Do not create a branch or a pull request yet. Report git status --short, the full gofmt-formatted content of the new test file, and the exact test output.
PROMPT
```

`\$PATH` 的转义保证 `$PATH` 留给沙箱使用，而不是在本地展开。

查看工具调用和完整回复。`codemode` 条目是 Harness 自己在 MCP 调用外层包的一层 JavaScript；下面的片段会打印所有 `mcp__...` 调用、显式检查是否存在非 `codemode` 且非 `mcp__` 的 Brain 本地工具调用，并打印回复内容以便你在第二轮前评审新测试文件（如果该轮出错或超时，也会自动回退读取 `Failure.Details`）：

```bash
python3 - <<'PY'
import json, os

reply = json.load(open(os.path.join(os.environ["RUN_DIR"], "turn1.json"), encoding="utf-8"))
failure = reply.get("Failure") or {}
payload = reply.get("Data") or failure.get("Details") or {}
print("Status:", reply.get("Status"), failure.get("Code", ""))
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
    if (title := call.get("Title") or "")
    and title != "codemode"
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

回复里还会带上 `get_sandbox` 返回的沙箱 ID、Go 版本和测试结果。一次成功的运行如下：

```text
=== RUN   TestExampleBlocks
=== RUN   TestExampleBlocks/explicit_blocks_are_preserved_and_separated
=== RUN   TestExampleBlocks/plain_commands_get_indexed_auto_titles
=== RUN   TestExampleBlocks/blank_examples_are_skipped_without_renumbering_titles
=== RUN   TestExampleBlocks/only_blank_examples_produce_no_blocks
--- PASS: TestExampleBlocks (0.00s)
    --- PASS: TestExampleBlocks/explicit_blocks_are_preserved_and_separated (0.00s)
    --- PASS: TestExampleBlocks/plain_commands_get_indexed_auto_titles (0.00s)
    --- PASS: TestExampleBlocks/blank_examples_are_skipped_without_renumbering_titles (0.00s)
    --- PASS: TestExampleBlocks/only_blank_examples_produce_no_blocks (0.00s)
=== RUN   TestExampleCommands
=== RUN   TestExampleCommands/extracts_explicit_blocks_and_preserves_internal_blank_lines
=== RUN   TestExampleCommands/ignores_pre-header_content_and_empty_blocks
=== RUN   TestExampleCommands/returns_no_commands_when_there_are_no_headers
--- PASS: TestExampleCommands (0.00s)
    --- PASS: TestExampleCommands/extracts_explicit_blocks_and_preserves_internal_blank_lines (0.00s)
    --- PASS: TestExampleCommands/ignores_pre-header_content_and_empty_blocks (0.00s)
    --- PASS: TestExampleCommands/returns_no_commands_when_there_are_no_headers (0.00s)
=== RUN   TestExampleBlocksCommandsRoundTrip
--- PASS: TestExampleBlocksCommandsRoundTrip (0.00s)
PASS
ok  	github.com/TencentCloudAgentRuntime/ags-cli/internal/cli	0.021s
```

三个顶层测试和七个子测试在 `0.021s` 内通过。Harness 从未把 GitHub 令牌发进沙箱，沙箱也只是通过 HTTPS 克隆了公开仓库。

同一个 Harness 也能处理真实的 Issue。把上面的提示词换成 Issue 链接即可：

```bash
agr harness prompt "$HARNESS_ID" --region "$AGR_REGION" --timeout 10m \
  "Read https://github.com/$GITHUB_OWNER/ags-cli/issues/<number> with the github MCP server, implement and test the fix in the ags-code Hands sandbox, then report the diff without pushing."
```

## 7. 第二轮：评审并通过 Brain 的 GitHub MCP 创建 Draft PR

第二轮必须落到同一个 Brain 实例和同一个 Hands 沙箱，因此先提取并校验第一轮的两个 ID。下面的命令会清空旧值；如果第一轮未成功或缺少任一 ID，会直接报错退出：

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

发送发布轮。命令开头的 `test -n` 会在 `RUN_DIR` 或任一 ID 为空时拒绝执行（避免 `agr` 在空 `--session-id` 下静默创建新会话而绕过第一轮）。这一轮先从 Hands 读回验证过的字节，然后只用 `github` MCP 创建分支、推送并创建 Pull Request：

```bash
test -n "${RUN_DIR:-}" && test -n "${SESSION_ID:-}" && test -n "${AFFINITY_ID:-}" &&
agr harness prompt "$HARNESS_ID" --region "$AGR_REGION" - \
  --session-id "$SESSION_ID" --affinity-id "$AFFINITY_ID" \
  --timeout 10m -o json > "$RUN_DIR/turn2.json" <<PROMPT
Read the exact verified file back from the ags-code Hands sandbox with read_file.

Then use only the github MCP server to create branch test/brain-hands-$HARNESS_NAME_SUFFIX from main in $GITHUB_OWNER/ags-cli, push that exact file, and open a Draft pull request against main. Use the title "test(cli): add unit tests for help example helpers" and a body that names the file, the verification command from Hands, and the test result.

Report the branch name, commit SHA, and pull request URL.
PROMPT
```

按审核同事 PR 的方式核实：打开链接，检查 draft 标记、base 分支、唯一改动的文件以及 CI 检查状态。先查看工具调用和回复末尾（即使该轮触发 `PROMPT_TIMEOUT`，也会回退读取 `Failure.Details`，确保已完成的部分工具调用可见）：

```bash
python3 - <<'PY'
import json, os

reply = json.load(open(os.path.join(os.environ["RUN_DIR"], "turn2.json"), encoding="utf-8"))
failure = reply.get("Failure") or {}
payload = reply.get("Data") or failure.get("Details") or {}
print("Status:", reply.get("Status"), failure.get("Code", ""))
calls = payload.get("ToolCalls") or []
for call in calls:
    title = call.get("Title") or ""
    if title.startswith("mcp__"):
        print(call.get("Status"), title)
brain_local = [
    (call.get("Status"), call.get("Title"))
    for call in calls
    if (title := call.get("Title") or "")
    and title != "codemode"
    and not title.startswith("mcp__")
]
print("Brain-local tool calls:", brain_local or "none")
print("\n--- Reply (tail) ---\n")
print((payload.get("Reply") or "")[-1200:])
PY
```

预期的 `mcp__` 序列是：`mcp__ags_code__read_file`，随后 `mcp__github__create_branch`、`mcp__github__push_files` 和 `mcp__github__create_pull_request`，且 `Brain-local tool calls: none`。模型在核对结果时，也可能出现 `mcp__github__pull_request_read` 或 `mcp__github__list_pull_requests`。

最终回复会包含分支名、commit SHA，以及形如 `https://github.com/<your-github-user>/ags-cli/pull/<number>` 的链接，并且 `draft: true`。如果较长的回复或恢复轮把 PR 链接放在了末尾 1,200 字符之前，可以打印完整的 `payload.get("Reply")`，或直接按分支 `test/brain-hands-$HARNESS_NAME_SUFFIX` 到 GitHub 网页端（`https://github.com/<your-github-user>/ags-cli/pulls`）查找；如果安装并登录了 GitHub CLI（`gh auth login`），也可以在终端核对元数据、改动文件和 CI 检查状态：

```bash
gh pr view "test/brain-hands-$HARNESS_NAME_SUFFIX" --repo "$GITHUB_OWNER/ags-cli" \
  --json number,isDraft,state,headRefName,baseRefName,url,files,statusCheckRollup
```

恢复时要幂等，避免重复创建。`agr harness prompt` 从不重发未完成的轮次：`PROMPT_TIMEOUT` 意味着这一轮结果未知，此时 `Data` 为 `null`，部分 `ToolCalls` 和 `Reply` 会保存在 `Failure.Details` 下（上面的检查脚本已经读取它）。重试之前，先查看这些部分工具调用，并到 GitHub 网页端（fork 仓库的 `Branches` 和 `Pull requests` 页签）或通过已登录的 `gh` CLI 核实：

```bash
gh pr list --repo "$GITHUB_OWNER/ags-cli" --head "test/brain-hands-$HARNESS_NAME_SUFFIX" --json number,url,isDraft
gh api "repos/$GITHUB_OWNER/ags-cli/branches/test/brain-hands-$HARNESS_NAME_SUFFIX" --jq .name
```

如果分支或 PR 已存在，就在同一会话里继续，只让它补齐缺失的步骤；不要新起一轮重复推送。GitHub MCP 服务返回瞬时 HTTP `502` 时同理：先列举，再重试一次，并确认没有创建重复的 PR。

## 8. 清理资源

```bash
python3 ../scripts/resources.py cleanup brain-hands --yes
```

脚本从 `.state/` 读取 ID、地域和端点，依次删除 Harness、Deployment、仍在运行的实例、Sandbox Tool、Model Provider、两份托管密钥（`brain-hands/github` 和 `brain-hands/ags-code`），最后把 Credential Provider 设为 `DISABLED` 并删除。它会等待删除完成、回查结果，中断后可以重跑。

如果在第 1 步中创建了专用 AGS API Key，也要把它删掉。该命令没有 `--yes` 参数：

```bash
agr apikey delete "$AGS_API_KEY_ID" --region ap-guangzhou
```

然后整理 GitHub：不再需要时，在 GitHub 网页端关闭 Draft PR 并删除 fork 上的测试分支，或使用已登录的 `gh` CLI（`gh auth login`）：

```bash
gh pr close --repo "$GITHUB_OWNER/ags-cli" "test/brain-hands-$HARNESS_NAME_SUFFIX" --delete-branch
```

`ap-guangzhou` 中的临时 Hands 沙箱无需处理：它会在空闲超时后自行停止，上面的工作流通过 `set_sandbox_timeout` 把该超时刷新为 600 秒。

## 常见问题

| 现象 | 原因与处理 |
| --- | --- |
| 创建 Harness 时报 `INVALID_MODEL_REFERENCE` | `zsh` 把 `"$MODEL_PROVIDER_ID:hy4"` 中的 `:h` 当作修饰符，结果只剩 `.y4`。写成 `"${MODEL_PROVIDER_ID}:hy4"` |
| 创建 AGS API Key 时报 `LimitExceeded.APIKeyQuota` | 账号密钥配额已满。复用已有密钥，或用 `agr apikey delete <key-id> --region ap-guangzhou` 删除无用密钥 |
| `ags-code` 的 `run_command` 在 Go 下载模块时因 60 秒请求上限失败 | 先把 `set_sandbox_timeout` 设为 600，然后在沙箱内异步执行长时间构建并轮询输出；缓存预热后同一条命令可以同步完成 |
| 第二轮 `PROMPT_TIMEOUT`，或 GitHub MCP 瞬时 `502` | `agr harness prompt` 从不重发轮次，被取消的轮次也可能已经完成。重试前先检查 GitHub 上已有的分支和 Pull Request，然后只让它补齐缺失步骤 |
| 约 15 秒后出现 `502 credential_resolution_failed` | 平台读不到密钥。检查 VPC NAT 出网和安全组规则。如果某地域新建的所有工具都这样失败而普通出网正常，请收集 Harness ID、Tool ID 和请求信息提交平台支持 |
| GitHub MCP 返回 `401`，或 AGS Code MCP 返回 `400`/`401` | 令牌无效或权限不足，或者 `--mcp-credential` 中的凭据用户 ID 与 scope 和 `agr credential secret set` 时不一致。二者都必须是 `brain-hands/github` 和 `brain-hands/ags-code` |
| 发布时出现 `ResourceInsufficient.HAVIPQuota` | VPC 的高可用虚拟 IP 配额已用完。换用有空闲 HAVIP 容量的 VPC，或释放不再使用的连接器 |
