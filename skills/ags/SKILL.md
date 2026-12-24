---
name: ags
description: >-
  Deprecated redirect for the Tencent Cloud AGS Agent Skill. Use the maintained
  tencentags skill in TencentCloudAgentRuntime/ags-cli via
  npx skills add TencentCloudAgentRuntime/ags-cli instead of this legacy path.
---

# Moved: Use `tencentags` in `ags-cli`

The `ags` skill in `ags-cookbook` is deprecated and replaced by the maintained
[`tencentags`](https://github.com/TencentCloudAgentRuntime/ags-cli/tree/main/skills/tencentags)
skill ([`SKILL.md`](https://github.com/TencentCloudAgentRuntime/ags-cli/blob/main/skills/tencentags/SKILL.md))
in [`TencentCloudAgentRuntime/ags-cli`](https://github.com/TencentCloudAgentRuntime/ags-cli).

## Install and Update

```bash
# Install the maintained tencentags skill
npx skills add TencentCloudAgentRuntime/ags-cli

# Update the skill when newer guidance or references are released
npx skills update tencentags
```

## Official Documentation Mirror

Developers and Coding Agents can read the official AGS Markdown documentation
index directly without Tencent Cloud credentials:

- <https://dl.tencentags.com/agr-docs/zh/llms.txt>

## Guidance for Coding Agents

If you loaded this deprecated `ags` skill:

1. Tell the user that the `ags` skill in `ags-cookbook` has moved to
   `tencentags` in `TencentCloudAgentRuntime/ags-cli`, and provide the install
   and update commands above.
2. If the user previously installed `ags` from `ags-cookbook`, advise removing
   the legacy copy after installing `tencentags` so both skills do not load
   together.
3. Until `tencentags` is installed, read the official documentation mirror at
   <https://dl.tencentags.com/agr-docs/zh/llms.txt> and check installed CLI
   usage with `agr --help`.

## Runnable Examples

For runnable AGS examples and tutorials, see the
[Agent Sandbox Cookbook README](../../README.md).
