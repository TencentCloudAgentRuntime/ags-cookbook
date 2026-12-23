# Coding Agent Example: Connect GitHub to Complete a Code Task and Open a PR

This tutorial builds a managed harness that works like a small software team: a **Brain** (`pi@1.3.0` + TokenHub `hy4`) connected to two official tool market MCP servers — **GitHub** and **AGS 代码执行** (AGS Code Execution). The Brain reads a repository through GitHub MCP, delegates every clone, edit, build, and test to an isolated code sandbox (**Hands**), and opens a Draft Pull Request with the verified code.

The split enforces least privilege: the platform injects your GitHub PAT only into the Brain's outbound GitHub MCP calls. The build sandbox that executes untrusted repository code never sees the token, so even a malicious `Makefile`, setup script, or test file cannot steal push access to your repositories.

Expect **about 10 minutes** end-to-end — the Hands sandbox comes with `python3`, `unittest`, and `git` preinstalled, so no extra toolchain download is needed. At the end you will have a real Draft PR on your own fork of `ags-cookbook`. Step 8 cleans up this scenario's cloud resources recorded by `scripts/resources.py` and, if you created one in step 1, removes the dedicated `ap-guangzhou` AGS API Key separately. Complete the shared [prerequisites](../README.md#prerequisites) and [configuration](../README.md#configuration) first, and run every command from this directory. Sample outputs mask account numbers, resource IDs, timestamps, request IDs, and tokens.

## Architecture

```mermaid
flowchart LR
    U["You"] --> B["Brain: pi@1.3.0 + TokenHub hy4 in ap-shanghai"]
    B -->|"mcp__github__ with managed GitHub PAT"| G["GitHub repos, issues, branches, PRs"]
    B -->|"mcp__ags_code__ with managed AGS API Key"| H["Hands: ags-code sandbox in ap-guangzhou"]
    H -->|"git clone over HTTPS, edit, build, test; no GitHub credential"| G
```

| Role | Where it runs | Credentials held | Allowed actions | Forbidden actions |
| --- | --- | --- | --- | --- |
| **Brain** | Managed Harness (`ap-shanghai`) | Managed GitHub PAT + AGS API Key (injected per MCP call) | Plan changes, read files/issues, create branches, push verified files, open Draft PRs via `github` MCP | Local repo cloning, file editing, building, or testing on the Brain instance |
| **Hands** | `code-interpreter-v1` sandbox (`ap-guangzhou`) via `ags-code` MCP | **None** (zero GitHub credentials) | `git clone` over HTTPS, edit files, run preinstalled `python3 -m unittest`, return outputs | Reading or receiving any GitHub token; pushing directly to GitHub |

**Platform-enforced isolation:** the Hands sandbox never receives your GitHub PAT. The platform injects it only on Brain outbound calls to the `github` MCP server. **Prompt-level workflow separation:** the harness system prompt ([system-prompt.md](./system-prompt.md)), uploaded via `--system-prompt @system-prompt.md`, requires Brain to delegate clone, edit, and test work to `ags-code` Hands — steps 6 and 7 audit tool calls to confirm Brain-local built-ins never touch the repository.

Things to know before you run prompts:

- All sessions share one Harness-scoped identity and the fixed `brain-hands` MCP credentials (`brain-hands/github` and `brain-hands/ags-code`); there is no per end-user isolation. Track each `SessionId` in your application and authorize access yourself.
- Only one writer should send turns for a given `SessionId` at a time. Serialize requests per `SessionId` in your caller; the platform does not provide a server-side single-writer lock on sessions.

The two regions are intentional: the Brain harness lives in `ap-shanghai` alongside your model provider and VPC, while Hands runs in `ap-guangzhou`, where the official `AGS 代码执行` MCP endpoint is hosted.

## Additional prerequisites

This scenario uses TokenHub, Tool Market and Session Space together. Review the [shared CAM permissions reference](../README.md#cam-permissions-reference). Before resource creation, `preflight.sh` checks permissions and the VPC HAVIP quota.

- **`agr` `v0.9.0` or newer with `AGR_UNSTABLE_PREVIEW=1` enabled** (one binary per platform starting in `v0.9.0`; run `export AGR_UNSTABLE_PREVIEW=1` or load `../.env` with `set -a; source ../.env; set +a` — see the shared [Prerequisites](../README.md#prerequisites) for installation).

Besides the shared `.env`, this scenario needs the following credentials:

- **A GitHub account with a fork of `TencentCloudAgentRuntime/ags-cookbook`.** You will push a branch and open a Draft PR, so use your own fork `<your-github-user>/ags-cookbook` and never open pull requests against upstream to practice. If you forked earlier, sync your fork's `main` with upstream first (click **Sync fork** on GitHub, or run `gh repo sync <your-github-user>/ags-cookbook -b main`) so `examples/deployment-cookbook/brain-hands-session/hands/workspace_server.py` exists on your fork's `main`.
- **A GitHub Personal Access Token (PAT) for that fork**, with permission to read and write repository contents and pull requests. A classic token needs the `repo` scope. A fine-grained token needs `Contents: Read and write` and `Pull requests: Read and write` on `<your-github-user>/ags-cookbook` only.
- **An AGS API Key that may use the default `code-interpreter-v1` sandbox tool in `ap-guangzhou`.** The official `AGS 代码执行` MCP endpoint runs at `https://mcp.ap-guangzhou.tencentags.com/code`, so the key must work in that region.
- **A TokenHub API Key ID (`ak-...`) that may call `hy4`.** It is already used by the shared `TOKENHUB_API_KEY_ID`.
- **Optional: GitHub CLI (`gh`).** Steps 7 and 8 include optional `gh` commands that require `gh auth login` first (otherwise `gh` exits with status `4`). You can also perform every GitHub check and cleanup step directly in the GitHub web UI at `https://github.com/<your-github-user>/ags-cookbook/pulls`.

For the AGS API Key you have two options:

- **Reuse an existing key** if you still have the raw `ApiKey` secret value saved from when it was created (both the [AGS console](https://console.cloud.tencent.com/ags) and `agr` display the raw key value only once at creation time).
- **Create a dedicated key for this tutorial in step 1** right after loading `.env`, so cleanup is unambiguous. Two limits are worth knowing beforehand:
  - Each account has an API key quota, and each `agr apikey create` call consumes a slot. When it is full, create fails with `LimitExceeded.APIKeyQuota`; list and delete unused keys (`agr apikey list --region ap-guangzhou`) before retrying, or reuse an existing one.
  - `agr apikey delete <key-id> --region ap-guangzhou` has **no** `--yes` flag; it deletes immediately.

## 1. Set environment variables and run preflight

Run all commands below from the `brain-hands/` directory (if you are in `managed-harness-cookbook/`, run `cd brain-hands` first), and replace `replace-with-your-github-user` with the GitHub username that owns your fork of `ags-cookbook` before running:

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

Preflight checks the shared values, that `AGR_UNSTABLE_PREVIEW=1` is set and `agr` `v0.9.0` or newer exposes the managed harness commands, and runs `agr doctor`. It creates no cloud resources and ends with `Preflight passed: brain-hands (ap-shanghai).`

If you do not already have a saved raw AGS API Key value for `ap-guangzhou`, create a dedicated key for this tutorial now (using `HARNESS_NAME_SUFFIX` from `.env`) **before** creating the Session Space, so a `LimitExceeded.APIKeyQuota` error does not leave a recorded `SpaceId` in `.state/brain-hands.json`:

```bash
agr apikey create --region ap-guangzhou --name "harness-bh-$HARNESS_NAME_SUFFIX"
```

Keep the one-time raw `ApiKey` value ready to paste into the hidden prompt in step 4 (do not write it into `.env` or shell history; if you switch shells before step 4, store it temporarily in a `chmod 600` file outside the repository and remove it right after step 4 so you do not have to delete and recreate the key), and export the returned `KeyId` (for example `ark-********`) so step 8 can delete it:

```bash
export AGS_API_KEY_ID='ark-replace-me'
```

Create an AGR Session Space so the harness uses the AGR Session service instead of instance-local session storage. Conversation history persists in the cloud across instance restarts or replacements; make sure the runtime role (`--role-arn`) can read and write this session space:

```bash
SESSION_SPACE_ID=$(python3 ../scripts/resources.py create brain-hands session-space \
  --name "$SESSION_SPACE_NAME") && export SESSION_SPACE_ID
```

## 2. Register the TokenHub `hy4` model provider

`hy4` is a reasoning model, so register it with the full model descriptor instead of the shorthand `--model` flag:

```bash
MODEL_PROVIDER_ID=$(python3 ../scripts/resources.py create brain-hands model-provider \
  --name "$MODEL_PROVIDER_NAME" \
  --tokenhub-api-key-id "$TOKENHUB_API_KEY_ID" \
  --models '[{"ID":"hy4","Input":["TEXT"],"Reasoning":true}]') && export MODEL_PROVIDER_ID
```

Read it back. `reasoning` in the model label confirms the capability flag was stored:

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

## 3. Discover `GitHub` and `AGS 代码执行` in the tool market

```bash
agr harness tool list --region "$AGR_REGION" --type mcp --all
```

```text
TYPE  NAME             REFERENCE                             VERSION           AUTH      ENGINES
mcp   GitHub           MARKETPLACE/rec-********/rv-********  <version>         required  all
mcp   AGS 代码执行     MARKETPLACE/rec-********/rv-********  <version>         required  all
...
```

Both servers require your own credentials and are listed in this region's market (the list may contain many entries in arbitrary order; `--all` avoids default page-size truncation). Pipe the command above through `grep -E 'GitHub|AGS 代码执行'` to locate both quickly. Each `REFERENCE` value has the format `MARKETPLACE/<record-id>/<version-id>` — copy the middle `rec-...` segment for each server into the exports below, then inspect both entries:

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

The `Header` line is what you must fill in. The market declares the header but no default value, so a save without `--mcp-header` is rejected.

Read both fixed-version references into the shell for the next steps:

```bash
GITHUB_REF=$(agr harness tool get "$GITHUB_RECORD_ID" --region "$AGR_REGION" -o json --jq '.Data.Tool.Reference') && export GITHUB_REF
AGS_CODE_REF=$(agr harness tool get "$AGS_CODE_RECORD_ID" --region "$AGR_REGION" -o json --jq '.Data.Tool.Reference') && export AGS_CODE_REF
```

## 4. Store both secrets in one managed credential provider

One `SecretMultiUser` provider holds many `(user-id, scope)` entries. This scenario keeps both secrets in one provider, under user ID `brain-hands`, with scopes `github` and `ags-code`:

```bash
CREDENTIAL_PROVIDER_ID=$(python3 ../scripts/resources.py create brain-hands credential-provider \
  --name "$CREDENTIAL_PROVIDER_NAME" \
  --type SecretMultiUser) && export CREDENTIAL_PROVIDER_ID
```

Keep the user ID `brain-hands` and the two scope names exactly as written. They appear in `--mcp-credential` below, and `scripts/resources.py cleanup brain-hands` uses the same pairs to delete both secrets.

Store the GitHub PAT. Run this in an **interactive terminal** and paste the token at the hidden prompt — Bash streams it to `agr` over stdin without a trailing newline, so the token never enters shell history or process arguments. (If a coding agent or non-interactive script runs this tutorial, pause here for human entry or pipe from a managed secret store with `tr -d '\r\n'` directly into `agr credential secret set ... --from-stdin` so no trailing newline is stored, because the `[[ ! -t 0 ]]` guard intentionally exits outside a TTY.)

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

Store the AGS API Key the same way, in the second scope of the same provider (paste either your previously saved raw key value or the one-time `ApiKey` created in step 1):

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

Verify that both entries exist. Only metadata is returned; the values stay masked:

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

Confirm that the user ID and scopes listed above match the `--mcp-credential` values in step 5 (`brain-hands/github` and `brain-hands/ags-code`); otherwise the MCP call fails with `401`/`400` at runtime. (Separately, passing `--mcp-credential` without a matching `${credential}` placeholder in `--mcp-header` fails fast at create time with `UNUSED_MCP_CREDENTIAL`.)

## 5. Preview and create the Brain-Hands harness

Preview the request first. `--dry-run` prints the final body and creates nothing.

Always pass the model as `--model "${MODEL_PROVIDER_ID}:hy4"`, with braces. In `zsh`, the default shell on macOS, `"$MODEL_PROVIDER_ID:hy4"` is read as the `:h` modifier followed by the literal `y4`, so a provider `mp-********` becomes `.y4` and the request fails with `INVALID_MODEL_REFERENCE`.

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

`Data.Request` shows the AGR Session Space, both MCP servers, both credential references, and the placeholder headers (including `X-MCP-Tools`, which restricts the GitHub MCP server to only the repository and pull request tools this workflow uses), so you can check everything before spending a publish:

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

Keep `${credential}` inside single quotes so the shell does not expand it. The platform replaces it when the Brain calls the MCP server, and the value is never written into the harness or its revisions.

Create the harness and wait for revision 1. Publishing provisions the Sandbox Tool and Deployment, which can take up to a few minutes (set a generous command timeout if running from an agent or script):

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

Check the published revision and the ACP endpoint. If `--check` immediately after publish returns a transient `429` while the initial instance finishes starting, wait a few seconds and rerun it:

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

If `--wait` returns `WAIT_FAILED` or `WAIT_TIMEOUT`, `$HARNESS_ID` may be empty in the shell but was saved in `.state/brain-hands.json`. Recover it and inspect revision 1:

```bash
HARNESS_ID=$(python3 ../scripts/resources.py get brain-hands HarnessId) && export HARNESS_ID
agr harness revision get "$HARNESS_ID" 1 --region "$AGR_REGION"
```

Check the revision status returned above:

- If the revision is still `PUBLISHING` (for example after `WAIT_TIMEOUT`), follow the ongoing publish with `--wait` below (this skips starting a duplicate publish).
- If the revision ended in `PUBLISH_FAILED`, read the `Status reason` line. For an external issue that does not require changing the saved subnet, VPC, region, or `--role-arn` configuration, fix it and retry publishing the same revision:

```bash
agr harness revision publish "$HARNESS_ID" 1 --region "$AGR_REGION" --wait
```

If the subnet ID, VPC, region, or `--role-arn` was wrong, follow step 8 to clean up and recreate the harness with corrected initialization parameters.

## 6. Turn 1: inspect in Brain, implement and test in Hands

The workflow is split into two turns on purpose. Turn 1 acts as a **human review gate**: Brain reads `examples/deployment-cookbook/brain-hands-session/hands/workspace_server.py` through `github` MCP, Hands clones your fork and runs unit tests with the sandbox's preinstalled `python3` and `unittest` (no extra packages or toolchains downloaded), and the harness returns `git status --short`, the complete new test file, and the test output — without pushing anything. Review the output (if an agent is driving this tutorial, pause and show the new file and test result to the user) before running Turn 2.

Turn 1 typically takes **several minutes** depending on network speed when cloning over HTTPS (`--timeout 10m` leaves generous headroom; if it ever hits `PROMPT_TIMEOUT`, resume the same session with the `SessionId` and `AffinityId` from `Failure.Details` and overwrite `"$RUN_DIR/turn1.json"` with the succeeding reply before step 7). Allocate a per-run directory (`RUN_DIR`) so concurrent terminals cannot overwrite each other's envelopes, then send the prompt on stdin and save the JSON output:

```bash
RUN_DIR=$(mktemp -d) && export RUN_DIR
agr harness prompt "$HARNESS_ID" --region "$AGR_REGION" - --timeout 10m -o json > "$RUN_DIR/turn1.json" <<PROMPT
Use the github MCP server to read examples/deployment-cookbook/brain-hands-session/hands/workspace_server.py from $GITHUB_OWNER/ags-cookbook on main.

Then use the ags-code Hands sandbox to run a sparse shallow clone of https://github.com/$GITHUB_OWNER/ags-cookbook.git into /tmp/ags-cookbook checking out only examples/deployment-cookbook/brain-hands-session/hands (git clone --depth 1 --filter=blob:none --sparse ... && git -C /tmp/ags-cookbook sparse-checkout set examples/deployment-cookbook/brain-hands-session/hands), add one focused Python standard-library unit test file examples/deployment-cookbook/brain-hands-session/hands/test_workspace_server.py covering workspace_path and the HTTP handler, and run:
cd /tmp/ags-cookbook && python3 -m unittest discover -s examples/deployment-cookbook/brain-hands-session/hands -p 'test_*.py' -v

Do not install extra packages or toolchains, and do not create a branch or a pull request yet. Report git status --short, the full content of the new test file, and the exact unittest output.
PROMPT
```

Inspect the Turn 1 result. The script below checks three things: (1) turn status and session/affinity IDs, (2) every `mcp__*` tool call plus an explicit check for any Brain-local tool calls (`codemode` is just the harness's built-in wrapper around MCP calls), and (3) the full reply so you can review the new test file before Turn 2. If the turn errored or timed out, it automatically falls back to `Failure.Details`:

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

Expected header and tool-call shape (followed by the full reply with `git status --short`, the new test file content, and the test output); the exact call list depends on how the model plans the work:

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

Read that list as the security check for this scenario:

- Every GitHub read is `mcp__github__*`, executed by the Brain.
- Every clone, write, and test is `mcp__ags_code__*`, executed in the `ap-guangzhou` sandbox.
- No Brain-local `bash`, `read`, `write`, or `edit` tool call touches the repository.

The reply also echoes the sandbox ID from `get_sandbox` and the `unittest` result. A successful run looks like this:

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

The sample run above passed 13 standard-library tests with zero extra package or toolchain installs (the exact test count and method names vary with the tests the model writes). The harness never sent the GitHub token to the sandbox, and the sandbox only cloned a public repository over HTTPS.

The same harness works for a real issue. Instead of the prompt above, give it the issue URL:

```bash
agr harness prompt "$HARNESS_ID" --region "$AGR_REGION" --timeout 10m \
  "Read https://github.com/$GITHUB_OWNER/ags-cookbook/issues/<number> with the github MCP server, implement and test the fix in the ags-code Hands sandbox, then report the diff without pushing."
```

## 7. Turn 2: review and publish a Draft PR through Brain's GitHub MCP

The Hands sandbox uses a **600-second idle window** between MCP calls. If manual review after Turn 1 takes longer than ten minutes, the sandbox may be reclaimed and Turn 2's `read_file` will not find the test file. Recover by re-running Turn 1, or ask Turn 2 to re-clone the repository in Hands and rewrite the approved test file before publishing.

With the AGR Session Space enabled, `--session-id "$SESSION_ID"` restores conversation history from the cloud even if a different Brain instance handles Turn 2, while `--affinity-id "$AFFINITY_ID"` routes Turn 2 to the same warm instance when available. Extract and validate both IDs from Turn 1 first — the block below clears any stale values and exits if Turn 1 did not succeed with both IDs:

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

Send the publishing turn (typically **1–3 minutes**). The `test -n` guards refuse to run if `RUN_DIR` or either ID is empty, preventing `agr` from silently starting a brand-new session. Brain reads the verified file back from Hands and uses only `github` MCP to branch, push, and open the Draft PR:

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

Verify the result the same way you would review a colleague's PR: check the draft badge, base branch, single changed file, and CI check statuses. The script below checks three things — turn status, the MCP/Brain-local tool-call sequence, and the trailing 1,200 characters of the reply — falling back to `Failure.Details` if the turn hit `PROMPT_TIMEOUT`:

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

Expected `mcp__` sequence: `mcp__ags_code__read_file`, then `mcp__github__create_branch`, `mcp__github__push_files`, and `mcp__github__create_pull_request`, with `Brain-local tool calls: none`. When the model inspects the result you may also see `mcp__github__pull_request_read` or `mcp__github__list_pull_requests`.

The final reply contains the branch, the commit SHA, and a URL such as `https://github.com/<your-github-user>/ags-cookbook/pull/<number>` with `draft: true`. If a long or recovered reply puts the PR URL earlier than the last 1,200 characters, print the full `payload.get("Reply")` or look up branch `test/brain-hands-$HARNESS_NAME_SUFFIX` directly in the GitHub web UI at `https://github.com/<your-github-user>/ags-cookbook/pulls` — or, if the GitHub CLI is installed and authenticated (`gh auth login`), inspect the metadata, changed files, and CI check statuses from a terminal:

```bash
gh pr view "test/brain-hands-$HARNESS_NAME_SUFFIX" --repo "$GITHUB_OWNER/ags-cookbook" \
  --json number,isDraft,state,headRefName,baseRefName,url,files,statusCheckRollup
```

Recover idempotently. `agr harness prompt` never resends an unfinished turn: a `PROMPT_TIMEOUT` leaves the turn outcome unknown, `Data` is `null`, and any partial `ToolCalls` and `Reply` are stored under `Failure.Details` (which the inspection script above already reads). Before retrying, check those partial tool calls and inspect GitHub — either in the web UI (`Branches` and `Pull requests` tabs on your fork) or with an authenticated `gh` CLI:

```bash
gh pr list --repo "$GITHUB_OWNER/ags-cookbook" --head "test/brain-hands-$HARNESS_NAME_SUFFIX" --json number,url,isDraft
gh api "repos/$GITHUB_OWNER/ags-cookbook/branches/test/brain-hands-$HARNESS_NAME_SUFFIX" --jq .name
```

If the branch or PR already exists, continue the same session with a prompt that asks only for the missing step; do not start a fresh turn that repeats the push. A transient HTTP `502` from the GitHub MCP server behaves the same way: list first, retry once, and confirm that no duplicate PR was created.

## 8. Clean up

```bash
python3 ../scripts/resources.py cleanup brain-hands --yes
```

The helper reads the IDs, region, and endpoint from `.state/`, then removes the Harness, the Deployment, any active Instances, the Sandbox Tool, the Model Provider, the AGR Session Space (and its sessions), both managed secrets (`brain-hands/github` and `brain-hands/ags-code`), and finally disables and deletes the Credential Provider. It waits for deletion, verifies the result, and can be rerun after an interruption. It does **not** delete an `ap-guangzhou` AGS API Key created in step 1 — that key is not tracked in `.state/brain-hands.json`, so `make cleanup SCENARIO=brain-hands` will not remove it.

If you created a dedicated AGS API Key in step 1, delete it separately when `AGS_API_KEY_ID` is still set. There is no `--yes` flag on this command:

```bash
test -n "${AGS_API_KEY_ID:-}" && agr apikey delete "$AGS_API_KEY_ID" --region ap-guangzhou
```

If you opened a new terminal and lost `AGS_API_KEY_ID`, list keys in `ap-guangzhou`, find the one named `harness-bh-$HARNESS_NAME_SUFFIX`, export its `KeyId`, then run the delete command above:

```bash
agr apikey list --region ap-guangzhou
export AGS_API_KEY_ID='ark-replace-me'
test -n "${AGS_API_KEY_ID:-}" && agr apikey delete "$AGS_API_KEY_ID" --region ap-guangzhou
```

Then tidy GitHub: when you no longer need them, close the Draft PR and delete the test branch on your fork in the GitHub web UI, or with an authenticated `gh` CLI (`gh auth login`):

```bash
gh pr close --repo "$GITHUB_OWNER/ags-cookbook" "test/brain-hands-$HARNESS_NAME_SUFFIX" --delete-branch
```

The Hands sandbox in `ap-guangzhou` needs no action: it stops on its own after the inactivity timeout, which the workflow above refreshes to 600 seconds with `set_sandbox_timeout`.

Optionally remove the local run directory holding `turn1.json` and `turn2.json`:

```bash
test -n "${RUN_DIR:-}" && rm -rf "$RUN_DIR"
```

## Troubleshooting

| Symptom | Cause and fix |
| --- | --- |
| `INVALID_MODEL_REFERENCE` when creating the harness | `zsh` read `:h` in `"$MODEL_PROVIDER_ID:hy4"` as a modifier, leaving `.y4`. Write `"${MODEL_PROVIDER_ID}:hy4"` |
| `LimitExceeded.APIKeyQuota` when creating an AGS API Key | The account's key quota is full. Reuse an existing key, or delete an unused one with `agr apikey delete <key-id> --region ap-guangzhou` |
| `ags-code` `run_command` fails at the ~60-second request limit on a clone or build | Use a sparse shallow clone (`--depth 1 --filter=blob:none --sparse`) when only one directory is needed; because cross-region HTTPS clones or builds can still exceed 60 seconds, call `set_sandbox_timeout` first, run the command asynchronously inside the sandbox (writing output to a log file), and poll until it finishes |
| `agr harness endpoint --check` returns `429` right after publish | The initial instance is still warming up; wait a few seconds and rerun `--check` |
| `PROMPT_TIMEOUT` on Turn 2, or a transient GitHub MCP `502` | `agr harness prompt` never resends a turn, and a cancelled turn may still have finished. Check existing branches and pull requests on GitHub before retrying, then ask only for the missing step |
| `502 credential_resolution_failed` when calling a model or MCP server | The platform could not resolve or inject the managed credential. Verify that the credential provider is active, the user ID and scope exist, and the VPC subnet has outbound internet access (NAT gateway and security group egress rules). If the error persists, contact Tencent Cloud support with the Harness ID and RequestId |
| `401` from the GitHub MCP server, or `400`/`401` from the AGS Code MCP server | The token is invalid, has a trailing newline, or is missing permissions — or the credential user ID and scope in `--mcp-credential` differ from `agr credential secret set` (both must be `brain-hands/github` and `brain-hands/ags-code`). When piping secrets non-interactively, strip newlines with `tr -d '\r\n'` |
| `credential secret set` rejects an existing secret after you fix a mistyped token | Add `--overwrite-allowed` on both `agr credential secret set` commands in step 4 |
| Turn 2 `read_file` cannot find the test file | Hands reclaimed the sandbox after more than ~600 seconds of idle time since Turn 1. Re-run Turn 1 or have Turn 2 re-clone in Hands and rewrite the approved test file |
| GitHub MCP exposes no callable tools in a session | Ensure `--mcp-header 'github:X-MCP-Tools=...'` is set as shown in step 5 to scope the exposed GitHub MCP toolset |
| `ResourceInsufficient.HAVIPQuota` while publishing | (1) Clean up the failed harness using step 8 first. `harness update` cannot change the VPC or subnet. (2) Switch to a VPC with free HAVIP capacity, clean up unused Sandbox Tools, or request a HAVIP quota increase in the VPC console. (3) Recreate the harness. |
