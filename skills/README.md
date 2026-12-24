# AGS Agent Skill (Moved)

The maintained AGS Agent Skill (**`tencentags`**) now lives in
[`TencentCloudAgentRuntime/ags-cli`](https://github.com/TencentCloudAgentRuntime/ags-cli)
at [`skills/tencentags/`](https://github.com/TencentCloudAgentRuntime/ags-cli/tree/main/skills/tencentags).

The legacy [`ags/SKILL.md`](./ags/SKILL.md) file in this repository is kept only
as a migration redirect for existing links and installations.

## Install and Update

Install and update the `tencentags` skill with the `skills` CLI:

```bash
npx skills add TencentCloudAgentRuntime/ags-cli
npx skills update tencentags
```

## Official Documentation Mirror

Developers and Coding Agents can read the official AGS Markdown documentation
index directly without Tencent Cloud credentials:

- <https://dl.tencentags.com/agr-docs/zh/llms.txt>

## Install the `agr` CLI

```bash
# One-line install (macOS / Linux)
curl -fsSL https://github.com/TencentCloudAgentRuntime/ags-cli/releases/latest/download/install.sh | sh

# Or via go install
go install github.com/TencentCloudAgentRuntime/ags-cli/cmd/agr@latest

agr version -o json
```

For credential setup and CLI usage, see the
[AGS CLI repository](https://github.com/TencentCloudAgentRuntime/ags-cli).
