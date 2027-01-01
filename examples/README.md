# Examples

This directory contains runnable AGS examples. Each example keeps its own README and Makefile so users can enter a single directory and follow one local path.

## How to choose an example

### Starter

- `mini-rl` — minimal code-sandbox tool-calling flow
- `hybrid-cookbook` — minimal Go control-plane + data-plane flow
- `html-processing` — dual-sandbox collaboration with visible output artifacts

### Advanced

- [`agent-registry-multi-agent`](./agent-registry-multi-agent/README.md) — discover five governed A2A agents through Agent Registry and invoke them from DeepSeek Harness
- [`agentway-cookbook`](./agentway-cookbook/README.md) — deploy, operate, and observe AgentWay through scenario-oriented Tencent AGS and TKE guides
- `browser-agent` — browser automation agent with an OpenAI-compatible LLM backend
- `local-service-tunnel` — custom sandbox workload accessing a user-managed local or private service through a WebSocket tunnel
- `data-analysis` — multi-context data workflow with multiple generated artifacts
- [`deployment-cookbook`](./deployment-cookbook/README.md) — Deployment management with `agr`, from httpbin basics and a native MCP server to a persistent agent workspace
- [`disk-cookbook`](./disk-cookbook/README.md) — sandbox storage: declare the system disk size and keep data on a persistent AgentCBS volume
- [`managed-harness-cookbook`](./managed-harness-cookbook/README.md) — create, publish, roll back, connect to, and scale platform-managed agent harnesses with `agr` (preview)
- [`session-cookbook`](./session-cookbook/README.md) — cloud Session persistence and versioned DSH/pi replica-handoff references
- `dind` — self-starting Docker-in-Docker Tool that runs a real Terminal-Bench Compose task with Harbor Oracle
- `envd-oci-env` — preserve OCI image environment variables when envd is PID 1
- `github-actions-sandbox` — evaluate candidate code in AGS from GitHub Actions and collect test reports
- [`harbor-ags`](./harbor-ags/README.md) — independent Harbor custom sandbox provider for AGS using Tencent Cloud SDK and a read-only envd Image Volume
- `harness-nix-volume` — package a self-contained Harness runtime with Nix and mount it into a custom image
- `mini-swe-agent` — SWE-bench evaluation with AGS SWE sandbox and SWE-ReX runtime
- `mobile-use` — Android / Appium automation in AGS
- `openclaw-cookbook` — run OpenClaw in AGS with official image, local management UI and COS persistence
- `osworld-custom-image` — open an OSWorld desktop and build a custom OCI image with automatic snapshots
- `shop-assistant` — browser shopping-flow automation with optional cookies
- `custom-image-go-sdk` — custom-image startup and data-plane execution in Go

### Heavy / external-dependent

- `osworld-ags` — overlay for upstream OSWorld; requires a separate checkout, Python 3.12.12, and an OSWorld-capable AGS tool
- `waa-ags` — overlay for upstream Windows Agent Arena; requires a separate checkout, a WAA-compatible AGS sandbox template, and an OpenAI-compatible model endpoint

## Shared local contract

Where practical, each example provides:

- `make setup` for dependency bootstrap
- `make run` for the primary local execution path
- `README.md` for prerequisites, environment variables, run steps, and expected results

Some heavier or externally overlaid examples are exceptions, but they should still document a single primary local path.

## Example list

| Example | Classification | Primary stack | Primary command | Notes |
|---|---|---|---|---|
| [`agent-registry-multi-agent`](./agent-registry-multi-agent/README.md) | advanced | Node.js + A2A + MCP + DSH | `make run`, then `make register` | Includes Registry discovery and collaboration-view DSH plugin source |
| [`agentway-cookbook`](./agentway-cookbook/README.md) | advanced | Kubernetes + Helm + Markdown | `make run` | Scenario guides for AgentWay on Tencent AGS and TKE; detailed guides are in Chinese |
| `browser-agent` | advanced | Python + browser sandbox + LLM | `make run` | Requires OpenAI-compatible LLM backend env vars |
| `local-service-tunnel` | advanced | Go/Python + custom sandbox + image volume | `make run` | Keeps service credentials local and forwards sandbox workload traffic through a user-managed WebSocket tunnel |
| `custom-image-go-sdk` | advanced | Go | `make run` | Requires custom tool/image setup in AGS account |
| `data-analysis` | advanced | Python + code sandbox | `make run` | Generates multiple output files |
| [`deployment-cookbook`](./deployment-cookbook/README.md) | advanced | agr CLI + Markdown + Python | Follow a scenario README | Covers deployment, scaling, lifecycle, affinity, a native MCP server, and a persistent agent workspace |
| [`disk-cookbook`](./disk-cookbook/README.md) | advanced | Python + AGS Cloud API | Follow `system-disk` or `agentcbs-volume` README | System disk size on the Tool and per sandbox start; a persistent AgentCBS volume through a VolumeTemplate |
| [`managed-harness-cookbook`](./managed-harness-cookbook/README.md) | advanced | agr CLI (preview) + Markdown | Follow a scenario README | Covers harness creation, revisions and rollback, the tool market, ACP connections, scaling, and session persistence; requires a VPC subnet and a TokenHub API key |
| [`session-cookbook`](./session-cookbook/README.md) | advanced | Docker + Node.js + Python | Follow a framework README | Cloud Session persistence and versioned DSH/pi replica-handoff references |
| `dind` | advanced | Docker + Compose + envd + Harbor + agr | `make run` | Creates a DinD Tool and runs a real Terminal-Bench Compose task with Harbor Oracle |
| `envd-oci-env` | advanced | Bash + Docker + agr | `make run` | Reproduces and validates envd OCI environment inheritance |
| `github-actions-sandbox` | advanced | Python + GitHub Actions + code sandbox | `make run` | Evaluate candidate code in AGS from GitHub Actions and collect test reports |
| [`harbor-ags`](./harbor-ags/README.md) | advanced | Python + Harbor + Tencent Cloud SDK | `make run` | External provider with envd Image Volume, Dockerfile builds and pinned Terminal-Bench validation |
| `harness-nix-volume` | advanced | Nix + custom image + image volume | `make build-images` then `make run` | Mount self-contained Harness dependencies into a main image |
| `html-processing` | starter | Python + browser/code sandboxes | `make run` | Good visual intro to dual-sandbox flow |
| `hybrid-cookbook` | starter | Go | `make run` | Minimal Go integration path |
| `mini-rl` | starter | Python + code sandbox | `make run` | Smallest Python example |
| `mini-swe-agent` | advanced | Python + SWE sandbox + LLM | `make run` | SWE-bench evaluation; requires mini-swe-agent and SWE-ReX repos |
| `mobile-use` | advanced | Python + mobile sandbox + Appium | `make run` | Heavy runtime dependencies and long-running device flow |
| `openclaw-cookbook` | advanced | Node.js + custom image + COS | `make run` | Run OpenClaw in AGS with official image; includes local management UI |
| `osworld-ags` | heavy | Python 3.12.12 + OSWorld overlay | `make setup` then `make run` | External checkout and template/tool requirements |
| `osworld-custom-image` | advanced | Python SDK + Docker | `make quickstart` | Desktop preview and Claude Code derived image |
| `shop-assistant` | advanced | Python + browser sandbox | `make run` | Cookie-free guest mode now supported |
| `waa-ags` | heavy | Python + Windows sandbox + LLM | `make setup` then `make run` | External WAA checkout, WAA-compatible AGS sandbox template, and OpenAI-compatible model endpoint required |

[`dsh-awv-pelican`](https://github.com/TencentCloudAgentRuntime/agc-cookbook/tree/main/examples/dsh-awv-pelican) has moved to Agent Cluster Cookbook.

From the repository root, you can use:

```bash
make examples-list
make example-setup EXAMPLE=<name>
make example-run EXAMPLE=<name>
```
