# Agent Sandbox Cookbook

Examples, tutorials, and utilities for building on Tencent Cloud Agent Sandbox / AGS.

## What this repo contains

- **Tutorials**: SDK and notebook-based onboarding
  - Set kernel limits for a non-root sandbox with [E2B](./tutorials/sdk/e2b/e2b_sysctl_en.ipynb), [Cloud API (Python, Chinese)](./tutorials/yunapi/python/sysctl.ipynb) or [Go](./tutorials/sdk/go/README.md#non-root-sandbox-kernel-settings)
- **Examples**: runnable browser, code, mobile, Go, and OSWorld demos
- **Dockerfiles**: custom Tool images and preset sandbox image references; see [`dockerfiles/README.md`](./dockerfiles/README.md)
- **Benchmarks**: [k6 stress scripts](./benchmarks/k6/README.md)
- **Utils**: debugging helpers and validated runtime source components such as envd

## Repository requirements

### Local tools

- `uv` for Python examples
- `python3` for local scripts
- `go` for Go examples
- `git`
- Docker is useful for some workflows, but not required for every example

### Python versions

- Most Python examples in `examples/` require **Python >= 3.12**
- `examples/osworld-ags` uses **Python 3.12.12**
- `uv` manages the required interpreter for each example.

### agr CLI

Several CLI-based examples and the [`tencent-ags` Agent Skill](https://github.com/TencentCloudAgentRuntime/ags-cli/tree/main/skills/tencent-ags) use the `agr` CLI:

```bash
# One-line install (macOS / Linux)
curl -fsSL https://github.com/TencentCloudAgentRuntime/ags-cli/releases/latest/download/install.sh | sh

# Or via go install
go install github.com/TencentCloudAgentRuntime/ags-cli/cmd/agr@latest

agr version -o json
```

For first-time credential setup, follow the
[official AGR CLI configuration guide](https://github.com/TencentCloudAgentRuntime/ags-cli#initialize-cli-credentials),
then run `agr status` and `agr doctor` before starting an example.

## Common environment variables

### AGS / E2B-compatible runtime

```bash
export E2B_API_KEY="your_ags_api_key"
export E2B_DOMAIN="ap-guangzhou.tencentags.com"
```

### Tencent Cloud control-plane examples

Some Go examples use Tencent Cloud API credentials:

```bash
export TENCENTCLOUD_SECRET_ID="your_secret_id"
export TENCENTCLOUD_SECRET_KEY="your_secret_key"
export TENCENTCLOUD_REGION="ap-guangzhou"
```


## Quick start

### 1. Browse available examples

```bash
make examples-list
```

### 2. Run a specific example

Most examples provide a local `make run` target:

```bash
make example-setup EXAMPLE=mini-rl
make example-run EXAMPLE=mini-rl
```

You can also enter an example directory directly and run its local `make setup` / `make run` targets.

## Example overview

| Example | Stack | Notes |
|---|---|---|
| [`agent-registry-multi-agent`](./examples/agent-registry-multi-agent/README.md) | Node.js + A2A + MCP + DSH | Discover five governed agents through Agent Registry and run an observable multi-agent delivery loop |
| [`agentway-cookbook`](./examples/agentway-cookbook/README.md) | Kubernetes + Helm + Markdown | Deploy, operate, and observe AgentWay on Tencent AGS and TKE |
| `browser-agent` | Python + browser sandbox + LLM | Browser automation agent |
| `custom-image-go-sdk` | Go | Custom-image / custom-tool startup |
| `data-analysis` | Python + code sandbox | Multi-context data workflow |
| [`deployment-cookbook`](./examples/deployment-cookbook/README.md) | agr CLI + Markdown + Python | Deployment, scaling, lifecycle, affinity, native MCP server, and persistent agent workspace scenarios |
| [`disk-cookbook`](./examples/disk-cookbook/README.md) | Python + AGS Cloud API | Sandbox storage: declare the system disk size, and keep data on a persistent AgentCBS volume |
| [`managed-harness-cookbook`](./examples/managed-harness-cookbook/README.md) | agr CLI (preview) + Markdown | Managed harness creation, revisions and rollback, the tool market, ACP connections, scaling, and session persistence |
| [`session-cookbook`](./examples/session-cookbook/README.md) | Docker + Node.js + Python | Cloud Session persistence and versioned DSH/pi replica-handoff references |
| `dind` | Docker + Compose + envd + Harbor + agr | Self-starting DinD Sandbox that runs a real Terminal-Bench Compose task with Harbor Oracle |
| `envd-oci-env` | Bash + Docker + agr | Preserve OCI image environment variables when envd is PID 1 |
| `github-actions-sandbox` | Python + GitHub Actions + code sandbox | Evaluate candidate code in AGS from GitHub Actions and collect test reports |
| [`harbor-ags`](./examples/harbor-ags/README.md) | Python + Harbor + Tencent Cloud SDK | Independent AGS provider with envd Image Volume; Dockerfile builds, Terminal-Bench execution and artifact collection |
| `harness-nix-volume` | Nix + custom image + image volume | Self-contained Harness dependency mount |
| `html-processing` | Python + browser/code sandboxes | Dual-sandbox HTML pipeline |
| `hybrid-cookbook` | Go | Minimal control-plane + data-plane flow |
| `mini-rl` | Python + code sandbox | Minimal RL tool-calling example |
| `mini-swe-agent` | Python + SWE sandbox + LLM | SWE-bench evaluation with AGS SWE sandbox |
| `mobile-use` | Python + mobile sandbox + Appium | Android automation |
| `openclaw-cookbook` | Node.js + custom image + COS | Run OpenClaw in AGS with official image |
| `osworld-ags` | Python 3.12.12 + OSWorld overlay | Heavy setup; requires an OSWorld-capable tool |
| `osworld-custom-image` | Python SDK + Docker | OSWorld desktop preview and custom OCI images with automatic snapshots |
| `shop-assistant` | Python + browser sandbox | E-commerce search / add-to-cart demo |
| `waa-ags` | Python + Windows sandbox + LLM | Run Windows Agent Arena on AGS via a small overlay |

See [examples/README.md](./examples/README.md) for per-example details and a starter/advanced/heavy picker.

## Moved to Agent Cluster Cookbook

- [`dsh-awv-pelican`](https://github.com/TencentCloudAgentRuntime/agc-cookbook/tree/main/examples/dsh-awv-pelican) runs multiple DeepSeek Harness Agents in one AWV workspace.
- [Agent Cluster Pod startup benchmark](https://github.com/TencentCloudAgentRuntime/agc-cookbook/tree/main/benchmarks/agent-cluster) measures Cube Pod startup latency and success rates.

## Agent Skill

The official AGS Agent Skill (**`tencent-ags`**) is maintained in [`TencentCloudAgentRuntime/ags-cli`](https://github.com/TencentCloudAgentRuntime/ags-cli/tree/main/skills/tencent-ags).

Install or update globally with the `skills` CLI (omit `-g` to install to the current project instead):

```bash
npx skills add TencentCloudAgentRuntime/ags-cli -g --skill tencent-ags
npx skills update tencent-ags -g
```

If you previously installed the legacy `ags` skill from this repository, remove it from the matching scope (`npx skills remove -g ags` for global, or `npx skills remove ags` for project).

For official AGS Markdown documentation (Chinese) readable directly by developers and Coding Agents without Tencent Cloud credentials, see the documentation mirror index: <https://dl.tencentags.com/agr-docs/zh/llms.txt>.

## Important DX notes

- Prefer `uv sync` + `uv run ...` for Python examples
- Do not assume root README defaults apply to every example; always check each example's README and `.env.example`
- AGS domains are region-specific; set `E2B_DOMAIN` explicitly for the region you want to use
- Some examples require pre-provisioned tools/templates in your AGS account

## Contributing

See [CONTRIBUTING.md](./CONTRIBUTING.md).

## License

Apache 2.0. See [LICENSE-Agent Sandbox Cookbook.txt](./LICENSE-Agent%20Sandbox%20Cookbook.txt).
