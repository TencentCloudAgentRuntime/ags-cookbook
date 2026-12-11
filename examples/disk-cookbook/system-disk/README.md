# System disk size for a custom sandbox

A `custom` sandbox has a system disk: the writable root filesystem mounted at
`/`. This example shows the two places where its size can be declared, and what
happens when both are set.

```text
SandboxTool  CustomConfiguration.Resources.Storage = 10Gi
   │
   ├─ StartSandboxInstance  (no CustomConfiguration)      → 10Gi   (inherits the Tool)
   └─ StartSandboxInstance  Resources.Storage = 20Gi      → 20Gi   (this sandbox only)
```

Resolution order: **sandbox start request > SandboxTool > platform default**.

## What the example does

1. Creates a `custom` SandboxTool with `Resources.Storage=10Gi` and waits until
   it is `ACTIVE`.
2. Starts a sandbox without `CustomConfiguration`. It inherits the Tool size.
3. Starts a second sandbox with `Resources.Storage=20Gi`. The start request
   wins for that sandbox; the Tool still declares 10Gi.
4. Prints the size each sandbox runs with, as reported by the API, re-reads the
   Tool, and exits non-zero if either the sandbox size or the Tool declaration
   does not match.

The Tool and both sandboxes are kept so you can inspect them in the console.
Run `make cleanup` when you are done.

## Prerequisites

- [`uv`](https://docs.astral.sh/uv/) (or pip and Python 3.11+, see below).
- An AGS account in the region you want to test.
- Tencent Cloud API credentials whose identity may call `CreateSandboxTool`,
  `DescribeSandboxToolList`, `StartSandboxInstance`,
  `DescribeSandboxInstanceList`, `StopSandboxInstance` and
  `DeleteSandboxTool`.

The example uses the public code interpreter image by default, so no image
build is needed. Set `IMAGE` and the related variables to run it against your
own image.

`ROLE_ARN` is required: AGS assumes that role to pull the image whenever
`ImageRegistryType` is `personal` or `enterprise`, which includes the default
image. Create it as described in [Create a custom sandbox](https://cloud.tencent.com/document/product/1814/129691):
a role for Agent Runtime with image pull permission, plus `cam:PassRole` on that
role for the caller.

## Environment variables

Copy `.env.example` to `.env` and fill in the required values.

| Variable | Required | Default | Description |
|---|---|---|---|
| `TENCENTCLOUD_SECRET_ID` / `TENCENTCLOUD_SECRET_KEY` | yes | – | [CAM API keys](https://console.cloud.tencent.com/cam/capi) |
| `TENCENTCLOUD_REGION` | no | `ap-guangzhou` | AGS region |
| `ROLE_ARN` | yes | – | CAM role AGS assumes to pull the image. Required while `IMAGE_REGISTRY_TYPE` is `personal` or `enterprise` |
| `IMAGE` | no | `ccr.ccs.tencentyun.com/ags-image/sandbox-code:latest` | Sandbox image |
| `IMAGE_REGISTRY_TYPE` | no | `personal` | `personal` (CCR) or `enterprise` (TCR) |
| `PORT` | no | `49999` | Port the image listens on. envd (`49983`) is exposed as well, see [Verify inside the sandbox](#verify-inside-the-sandbox) |
| `PROBE_PATH` | no | `/health` | HTTP readiness probe path on that port |
| `COMMAND` / `ARGS` | no | `/init`, `sleep,infinity` | Comma separated. `Command` is required for a `custom` Tool; set both to match your own image. `ARGS=` (empty) sends no `Args` |
| `CPU` / `MEMORY` | no | `2`, `2Gi` | Sandbox CPU and memory |
| `TOOL_DISK` | no | `10Gi` | System disk declared on the Tool |
| `INSTANCE_DISK` | no | `20Gi` | System disk declared on one sandbox start |
| `INSTANCE_TIMEOUT` | no | `30m` | Sandboxes are reclaimed after this |

`TOOL_DISK` and `INSTANCE_DISK` must be within the system disk limit of your
account in that region; see [Supported sizes](#supported-sizes-and-quota).

## Run

The defaults — a 10Gi Tool disk and a 20Gi sandbox disk — stay within the 20Gi
per-disk limit of a new account, so the example runs as is. If your account
limit is lower than the default, or you want other sizes, set `TOOL_DISK` and
`INSTANCE_DISK` to values within the limit; otherwise the API rejects the
request with a quota error.

```bash
cp .env.example .env    # fill in the credentials
make setup              # optional: install dependencies now (make run also does it)
make run                # create the Tool and two sandboxes
make cleanup            # stop both sandboxes and delete the Tool
```

Without `uv`:

```bash
pip install "tencentcloud-sdk-python-common>=3.1.32"
python3 scripts/run.py
python3 scripts/cleanup.py
```

### Reruns and `.state/`

`make run` records the Tool ID and its region in `.state/` (git-ignored);
`make cleanup` stops every sandbox of that Tool, deletes it, and empties
`.state/`.

- Run `make cleanup` before the next `make run`, also after a run that failed
  part-way: the Tool, and any sandbox that did start, still exist. While
  `.state/` tracks a Tool that can still run sandboxes, `make run` stops and
  asks for `make cleanup` instead of losing track of it.
- A Tool that ended up `FAILED`, for example because the image could not be
  pulled, is deleted and replaced on the next `make run`.
- `.state/` belongs to the region that created it. To switch regions, run
  `make cleanup` with the original `TENCENTCLOUD_REGION` first.
- `make run` checks `TOOL_DISK` and `INSTANCE_DISK` against the supported sizes
  before creating anything. The account limit is checked by the API.

## Expected output

```text
Created SandboxTool system-disk-1207143614: sdt-6per8nqb
tool status: ACTIVE
Tool reports Resources.Storage = 10Gi
Started sandbox ilshx32qm457prtvtmqezezdhcho5pb7lpzpge3j
sandbox ilshx32qm457prtvtmqezezdhcho5pb7lpzpge3j status: RUNNING
Started sandbox ymsupua5qbwqqumspkrzifzmtevepbuamzjpayjk
sandbox ymsupua5qbwqqumspkrzifzmtevepbuamzjpayjk status: RUNNING

scenario                  sandbox                                   declared  effective
inherit the Tool          ilshx32qm457prtvtmqezezdhcho5pb7lpzpge3j  10Gi      10Gi
override at start (20Gi)  ymsupua5qbwqqumspkrzifzmtevepbuamzjpayjk  20Gi      20Gi

Both sandboxes run with the declared sizes. The Tool still declares 10Gi; the 20Gi sandbox does not change it.
Run `make cleanup` to stop the sandboxes and delete the Tool.
```

`DescribeSandboxInstanceList` reports a sandbox's `Resources.Storage` in MiB
(`10240Mi` for `10Gi`, `20480Mi` for `20Gi`), while `DescribeSandboxToolList`
returns the Tool's value as declared (`10Gi`). The example converts the sandbox
value back to GiB for readability.

## Verify inside the sandbox

Connect to a sandbox the way you normally do — the console terminal, or your
data-plane client such as the E2B SDK — and check the root filesystem. The E2B
SDK runs commands and file operations through envd on port `49983`, so the
example exposes that port next to the image port; declare it as well when you
write your own `CreateSandboxTool` request.

```bash
df -h /
```

```text
Filesystem      Size  Used Avail Use% Mounted on
overlay2        9.8G   16M  9.3G   1% /
```

The sandbox that declared 20Gi reports `20G` here. The size shown by `df` is
slightly smaller than the declared value because the filesystem keeps metadata
and reserves blocks. A difference of a couple of percent is expected.

## Supported sizes and quota

`Resources.Storage` takes `<positive integer>Gi`, for example `20Gi`. Other
units (`G`, `Mi`, `Ti`) are rejected.

| Item | Value |
|---|---|
| Supported sizes | `1Gi`–`100Gi` in 1Gi steps, `105Gi`–`300Gi` in 5Gi steps, plus `128Gi` and `256Gi` |
| Platform maximum | 300Gi per disk |
| Account limit | Per account and region. A new account starts at 20Gi per disk; larger sizes require a quota increase (up to 300Gi) |

The example defaults to 10Gi and 20Gi so it fits the 20Gi limit of a new
account. When the requested size is above the limit, the API rejects it and the
message names the effective limit of your account and the sizes available to
you.

## API requests

`CreateSandboxTool` request body. The Tool declares 10Gi, so every sandbox of
this Tool uses 10Gi unless a start request says otherwise. `Command` is required
for a custom Tool.

```json
{
  "ToolName": "system-disk-demo",
  "ToolType": "custom",
  "NetworkConfiguration": { "NetworkMode": "PUBLIC" },
  "RoleArn": "qcs::cam::uin/<your-uin>:roleName/<your-role-name>",
  "CustomConfiguration": {
    "Image": "ccr.ccs.tencentyun.com/ags-image/sandbox-code:latest",
    "ImageRegistryType": "personal",
    "Command": ["/init"],
    "Args": ["sleep", "infinity"],
    "Ports": [
      { "Name": "http", "Port": 49999, "Protocol": "TCP" },
      { "Name": "envd", "Port": 49983, "Protocol": "TCP" }
    ],
    "Probe": {
      "HttpGet": { "Path": "/health", "Port": 49999, "Scheme": "HTTP" },
      "ReadyTimeoutMs": 30000, "ProbeTimeoutMs": 1000, "ProbePeriodMs": 1000,
      "SuccessThreshold": 1, "FailureThreshold": 30
    },
    "Resources": { "CPU": "2", "Memory": "2Gi", "Storage": "10Gi" }
  }
}
```

`StartSandboxInstance` request body for one sandbox with a different size.
`Resources` is replaced as a whole, so `CPU` and `Memory` must be sent together
with `Storage`.

```json
{
  "ToolId": "sdt-fhvjpb4r",
  "Timeout": "30m",
  "CustomConfiguration": {
    "Resources": { "CPU": "2", "Memory": "2Gi", "Storage": "20Gi" }
  }
}
```

Omitting `CustomConfiguration` keeps the Tool configuration.

## Common errors

| Cause | Error code | Message |
|---|---|---|
| Above the account limit | `InvalidParameterValue` | `DiskSize "305Gi" exceeds the system disk limit 300Gi of this account in region ap-guangzhou; allowed: 1-100 (1Gi step), 105-300 (5Gi step), or 128/256 up to 300Gi` |
| Not a supported size | `InvalidParameterValue` | `DiskSize must be one of: 1-100 (1Gi step), 105-300 (5Gi step), or 128/256, got "103Gi"` |
| Wrong unit | `InvalidParameterValue` | `DiskSize must be one of: 1-100 (1Gi step), 105-300 (5Gi step), or 128/256, got "50G"` |
| `Storage` sent at start without `CPU`/`Memory` | `InvalidParameter` | `Resources: CPU is required; Memory is required` |
| `ROLE_ARN` not set | `MissingParameter.RoleArn` | `RoleArn is required when ToolType is custom and CustomConfiguration.ImageRegistryType is one of [enterprise, personal]` |
| Tool never becomes `ACTIVE` | – | The Tool entered `FAILED`; its `StatusReason` explains why, usually an image that cannot be pulled or a role that cannot access it. Fix the cause and run `make run` again: it replaces the `FAILED` Tool |
| `.state/` tracks a Tool from an earlier run | – | `.state/ still tracks SandboxTool <tool-id> (ACTIVE) from a previous run`. Run `make cleanup` first |
| `.state/` was created in another region | – | `.state/ holds resources created in <region>, but TENCENTCLOUD_REGION is ...`. Run `make cleanup` with that region first |

In the first row the limit reported is the one of the account used for the
request: a new account sees `20Gi` there instead of `300Gi`.

The size rows show what the API returns when you call it directly. `make run`
checks the unit and the supported sizes first, so for `305Gi`, `103Gi` or `50G`
it stops before creating anything, with `is not a supported size` or
`use a positive integer with the Gi suffix`. A supported size above your account
limit is still rejected by the API. Rows without an error code are reported by
the example itself.

## Cleanup

`make cleanup` stops every sandbox of the Tool and then deletes the Tool. The
sandboxes also stop on their own after `INSTANCE_TIMEOUT`, but the Tool stays
until you delete it. When `.state/` holds no Tool, `make cleanup` only empties
`.state/`.
