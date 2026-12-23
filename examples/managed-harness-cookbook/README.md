# Managed Harness Cookbook

This directory introduces managed harnesses with `agr` through independently runnable examples. The platform provides the agent runtime image (the Harness Engine); you choose the engine, models, system prompt, and Skills, Plugins, and MCP servers from the tool market or a private Registry. The first publish creates a Sandbox Tool and a Deployment for you, and the harness is served over [ACP](https://agentclientprotocol.com).

Compared with the [Deployment Cookbook](../deployment-cookbook/README.md): the Deployment Cookbook builds its own images and creates the Tool and Deployment itself. This directory builds no images; the harness manages the underlying Tool and Deployment.

## Core concepts

| Resource | Description | Command |
| --- | --- | --- |
| Model provider | One model service source (TokenHub or an OpenAI-compatible service) and its registered models. Every change creates an immutable revision | `agr model-provider` (alias `agr mp`) |
| Harness | The editable **draft**: engine and version, models, system prompt, Skills, Plugins, MCP, session space | `agr harness` |
| Harness revision | An **immutable snapshot** of the draft that also pins the current revision of each model provider. Revisions are what you publish | `agr harness revision` |
| Sandbox Tool / Deployment | Runtime resources the platform creates on the first publish and reuses afterwards | IDs shown by `agr harness get` |

A configuration change always follows **edit the draft (`update`) → freeze a revision (`revision create`) → publish (`publish`)**. Publishing affects only instances created afterwards; it does not restart existing instances or interrupt existing sessions.

**A new session can still reach an old instance after publishing.** To verify a new revision, delete the old instances as shown in [revisions](./revisions/README.md#3-freeze-and-publish-revision-2), then send a prompt. A new SessionId alone does not ensure the new revision is used.

## Prerequisites

- **`agr` `v0.9.0` or newer** with credentials initialized. Managed harness commands (`harness`, `model-provider`, and related APIs) require **runtime preview** to be enabled (see below). Install with the one-line installer, [Homebrew](https://brew.sh), or Go:

  ```bash
  curl -fsSL https://dl.tencentags.com/agr-cli/latest/install.sh | VERSION=v0.9.0 sh
  # Homebrew:
  # brew install TencentCloudAgentRuntime/tap/agr-cli
  # Go 1.25 or newer:
  # go install github.com/TencentCloudAgentRuntime/ags-cli/cmd/agr@v0.9.0
  ```

  Starting with `v0.9.0`, each platform ships a **single `agr` binary** that runs in **stable** mode by default. To enable preview commands, export **`AGR_UNSTABLE_PREVIEW=1`** in your shell. If you set it in `.env`, run `set -a; source .env; set +a` in Bash or Zsh to export all settings before running `agr`.

  ```bash
  export AGR_UNSTABLE_PREVIEW=1
  agr version -o json --jq '.Data.Channel'   # expect preview
  agr harness --help
  agr harness web --help
  agr model-provider --help
  agr status
  agr doctor
  ```

  While preview is enabled, text-mode commands print a `[PREVIEW]` notice on stderr; JSON envelopes set `Meta.Channel` to `"preview"`.

- A **VPC subnet and security group** in the target region. Managed harnesses support VPC networking only. Instances need outbound access to model services, Registry, and MCP servers, so make sure the VPC has a NAT gateway or another public egress. Creating the underlying Sandbox Tool can consume a high-availability virtual IP (HAVIP) from the per-VPC quota. Prefer a dedicated or idle VPC. After each scenario, run `make cleanup SCENARIO=<scenario>` or `python3 scripts/resources.py cleanup <scenario> --yes` to release network resources held by the Tool. If publishing fails, check HAVIP usage in the VPC console.
- The **ApiKeyId of a TokenHub API key** (for example `ak-...`). A model provider stores only the ApiKeyId; Harness, ModelProvider, and their revisions do not contain the key value. At publish time, the platform reads the key and writes it as a literal in the underlying Sandbox Tool's `NetworkPolicy` header-injection rules. Anyone with permission to describe that Tool can read the key, so treat Tool read access as access to the key.

### CAM permissions reference

Configure the runtime role using the [custom sandbox role and permission guide](https://cloud.tencent.com/document/product/1814/129691), then check the permissions for your scenario.

| Identity | Responsibilities and key permissions |
| --- | --- |
| CLI caller | Read and write harnesses, revisions and model providers. Grant the caller `cam:PassRole` on the selected runtime role. |
| CLI caller (harness creator) | Create, describe, update and delete underlying Sandbox Tools and Deployments. Key actions include `ags:CreateSandboxTool`, `ags:CreateDeployment` and `ags:AcquireDeploymentToken`. Instance lookup and cleanup require `ags:DescribeSandboxInstanceList` and `ags:StopSandboxInstance`. Later publishes and deletes continue to use the creator's identity. |
| CLI caller (scenario-specific) | Session Space requires space creation, lookup and deletion. Tool Market requires Registry reads and credential provider management. Brain-hands also lists AGS API keys in Guangzhou and needs create and delete permissions when using a dedicated key. |
| Runtime role (`--role-arn`) | Allow the service principal `ags.cloud.tencent.com` to call `sts:AssumeRole` in the trust policy. All scenarios require `tokenhub:DescribeApiKey`. Tool Market also requires `ags:DescribeRegistryRecord` and `ags:GetRegistryRecordFileDownloadURL`. Session Space requires session read/write permissions including `ags:CreateSession` and `ags:DescribeSession`. |

`SecretMultiUser` resolves credentials for the specified user and scope through platform-managed Workload Identity.

| Where a CAM error occurs | Identity to check |
| --- | --- |
| CLI list, create or role passing | Verify the current CLI caller's permissions on the resource and its `cam:PassRole` grant on the runtime role. |
| Platform role assumption, TokenHub or Registry reads, or session access | Inspect the trust policy and attached policies of `--role-arn`. |
| Underlying Tool or Deployment access during a later publish or delete | Verify that the original harness creator still has permission to manage those resources. |

Every example runs in `ap-shanghai` and passes the region explicitly. Sample output masks account numbers, resource IDs, timestamps, and request IDs.

Each example creates its own resources. Creation commands use `scripts/resources.py` to call `agr`, capture the returned IDs and save them with the region, control-plane endpoint and a fingerprint of the credential ID in `.state/<scenario>.json`. Other steps use `agr` directly. Run the cleanup section when finished.

Run `make run` in this directory to list the scenarios. It only prints navigation and creates no cloud resources.

## Configuration

The helper scripts require Bash and Python 3.9 or later. Python 3.9 and 3.10 can read the SecretID from the standard TOML `[auth]` section written by `agr` without additional packages. Prepare the shared configuration once from this directory:

```bash
make setup
```

Edit `.env` using [.env.example](./.env.example): set the region, role ARN, subnet, security group, TokenHub ApiKeyId and a unique name suffix. All scenarios load this file.

For a custom control-plane endpoint, set `AGR_CLOUD_ENDPOINT` in `.env` or use your existing `agr` configuration. Keep that configuration consistent throughout the tutorial. The helper reads the effective endpoint from `agr config show`, including the CLI default, and records it as `CloudEndpoint` before creating resources. Use the same credentials for all steps. The helper fingerprints the effective Tencent Cloud SecretID and saves only that fingerprint. It rejects per-create `--cloud-endpoint`, `--config`, `--secret-id`, `--secret-key` and `--token` overrides.

Then check the scenario you want to run:

```bash
make preflight SCENARIO=simple
```

Preflight verifies that `agr version -o json` reports `"preview"` in `Data.Channel`. It checks required values, the managed harness CLI commands, scenario-specific `agr schema` probes (`session.space.create` for `scaling-session` and `brain-hands`; `credential.provider.create` and `credential.secret.set` for `tool-market` and `brain-hands`; `apikey.create` for `brain-hands`), and `agr doctor`. It also runs CAM and VPC checks via `scripts/check_prereqs.py` (see below). `connect` additionally checks that the CLI includes `harness web` and requires `curl`. Missing `npx` or Node.js 22.13 or newer produces a warning: only the optional acpx example needs them, so you can continue with the other connection methods. Preflight creates no cloud resources. If it fails, fix the reported problem before continuing.

`scripts/check_prereqs.py` validates the `AGR_ROLE_ARN` format, probes the caller's AGS read permissions for the scenario, and checks runtime role existence, trust and attached policies, subnet IP availability, security group existence and VPC HAVIP quota. Read probes cannot verify write access. If the caller lacks `cam:GetRole`, `cam:ListAttachedRolePolicies`, `cam:GetPolicy`, or `vpc:Describe*` permissions, preflight warns which checks require manual verification. Set `PREFLIGHT_ALLOW_FULL_HAVIP=1` only when intentionally reusing an existing gateway in a VPC at quota. `PREFLIGHT_SKIP_CLOUD_CHECKS=1` skips direct CAM and VPC checks while retaining the AGS read probes.

The creation helper returns the ID to the shell and records it for later steps. If a wait fails after the service returns an ID, the ID is kept for cleanup. If `AGR_UNSTABLE_PREVIEW` is unset, empty, or set to a value that enables preview in `agr v0.9.0` (`1`, `t`, `T`, `true`, `True`, `TRUE`), `scripts/resources.py` sets `AGR_UNSTABLE_PREVIEW=1` for the `agr` subprocess. Disabled or invalid values such as `0`, `false`, or `bogus` stop the helper before it runs `agr`. For direct `agr` commands in a fresh terminal, enable preview with `export AGR_UNSTABLE_PREVIEW=1` or load `.env` as above. To recover a variable in a new terminal with preview enabled and the same `agr` on `PATH`:

```bash
set -a
source .env
set +a
HARNESS_ID=$(python3 scripts/resources.py get simple HarnessId) && export HARNESS_ID
```

You can clean up independently of the tutorial, using the recorded region, endpoint and IDs:

```bash
python3 scripts/resources.py cleanup simple --dry-run
make cleanup SCENARIO=simple
```

`make cleanup` loads `.env` if it exists. Both cleanup entry points use the recorded endpoint and region and check the current credential fingerprint before any cloud calls. Use the original SecretID. A rotated key or renewed STS session with a different SecretID requires manual cleanup. Cleanup waits for deletion, checks that the resources are absent, and can be rerun after an interruption.

Older state files without the recorded endpoint or credential fingerprint are kept for manual recovery. Use the saved IDs, verify the original account, region and endpoint, then delete and check those resources with `agr` under that account. Archive the state file only after verifying the resources are gone.

If a network interruption leaves a create result unknown, check the resource name recorded under `Pending` with `agr list/get` at the recorded endpoint and finish that cleanup manually before removing the state file. Do not retry an unknown create blindly.

## Examples

| Example | Description |
| --- | --- |
| [simple](./simple/README.md) | Register a TokenHub model, create a harness and wait for the first revision, check the ACP endpoint, send one prompt, and clean up every resource. |
| [revisions](./revisions/README.md) | Edit the draft, compare differences, publish a new revision, roll back; pick up a model provider update through a new revision, and confirm that a failed publish leaves the live revision untouched. |
| [connect](./connect/README.md) | Five ways to connect to a DSH harness: multi-turn `prompt`, `acp` for editors, `proxy` for local debugging, `endpoint` for the real ACP address, and `web` for the native browser console. Includes a `curl` walkthrough of ACP Streamable HTTP. |
| [tool-market](./tool-market/README.md) | Browse and add official MCP servers, Skills, and Plugins from the tool market: an MCP server without credentials, one with a managed credential, fixed versions and upgrades, and every restriction that applies to tool market references. |
| [scaling-session](./scaling-session/README.md) | Set instance size, on-demand start, and idle policy through the initialization configuration; keep sessions across instances with a session space; and learn which underlying settings you can adjust directly with Deployment commands. |
| [brain-hands](./brain-hands/README.md) | Build a coding agent with two official MCP servers: the Brain reads GitHub and opens a Draft PR with a managed PAT, while the Hands clones, edits, and runs `python3 -m unittest` in an isolated `ags-code` sandbox that never receives the PAT. |

In each scenario directory, `README.md` is English and `README_zh.md` is Chinese.

## Conventions for agents and scripts

- Commands that support `-o json` use one envelope: `Status`, `Data`, and `Failure{Code,Kind,Message,Hint,Fix,Details}`. Use `Failure.Kind` for categories such as `not_found`, and `Failure.Code` for specific errors; do not match `Message`. `harness acp` carries raw ACP over stdio instead; launch it with `-o text`, including when your configured default is JSON.
- `agr harness status <harness-id> -o json --jq '.Data.Next'` returns the suggested next command, or an empty string when nothing is pending.
- `agr schema harness.create -o json` lists flags, request schema, mutation/auth metadata, and common failure codes; `--dry-run` prints the final request without sending it.
- Without a TTY, `harness delete` and `model-provider delete` fail immediately with `CONFIRMATION_REQUIRED` unless `--yes` is set; they never wait for input.
- `harness create` and `model-provider create` are not idempotent, and the CLI never retries them. After a timeout, check with `agr harness list --name <name>` before creating again.
- With a session space, all sessions of one harness use its Harness ID as UserId. Your application must track session ownership and authorize access; this does not automatically isolate your application's users.
- An MCP credential reference fixes a provider, UserId and scope in the harness configuration. All sessions using that MCP share that credential; changing SessionId does not select a different user's credential. See [tool-market](./tool-market/README.md#4-add-an-mcp-server-that-needs-an-api-key).
- Serialize requests for each SessionId in your application. Session persistence does not coordinate concurrent writers; do not send turns from two instances to the same session at once.
