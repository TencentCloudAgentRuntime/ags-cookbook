# 自定义沙箱的系统盘大小

`custom`（自定义）类型沙箱有一块系统盘，也就是挂载在 `/` 的可写根文件系统。本示例演示声明系统盘大小的两个位置，以及两处同时声明时的取值规则。

```text
SandboxTool  CustomConfiguration.Resources.Storage = 10Gi
   │
   ├─ StartSandboxInstance  （不传 CustomConfiguration）      → 10Gi   （沿用工具声明）
   └─ StartSandboxInstance  Resources.Storage = 20Gi          → 20Gi   （只对本次沙箱生效）
```

生效优先级：**启动沙箱时的声明 > 创建工具时的声明 > 平台默认值**。

## 示例做了什么

1. 创建一个 `custom` 类型的沙箱工具，`Resources.Storage=10Gi`，等待状态变为 `ACTIVE`。
2. 启动一个不传 `CustomConfiguration` 的沙箱，它沿用工具声明的 10Gi。
3. 再启动一个 `Resources.Storage=20Gi` 的沙箱，本次启动的声明覆盖工具声明，工具本身仍然是 10Gi。
4. 输出两个沙箱实际生效的系统盘大小，并回读工具声明；任一处与声明值不一致时，脚本以非 0 退出。

工具和两个沙箱会保留，方便你在控制台查看。用完执行 `make cleanup` 清理。

## 前提条件

- 已安装 [`uv`](https://docs.astral.sh/uv/)（或使用 pip + Python 3.11+，见下文）。
- 在目标地域已开通 AGS。
- 腾讯云 API 密钥，且该身份有权调用 `CreateSandboxTool`、`DescribeSandboxToolList`、`StartSandboxInstance`、`DescribeSandboxInstanceList`、`StopSandboxInstance`、`DeleteSandboxTool`。

示例默认使用公共的 code interpreter 镜像，不需要自己构建镜像。要验证自己的镜像，设置 `IMAGE` 及相关变量即可。

`ROLE_ARN` 为必填：当 `ImageRegistryType` 为 `personal` 或 `enterprise`（默认镜像即属于此类）时，AGS 需要扮演该角色拉取镜像。按[创建自定义沙箱](https://cloud.tencent.com/document/product/1814/129691)的说明创建：一个具备镜像拉取权限的 Agent Runtime 服务角色，并给调用方授予该角色的 `cam:PassRole`。

## 环境变量

把 `.env.example` 复制为 `.env`，填写必需项。

| 变量 | 是否必填 | 默认值 | 说明 |
|---|---|---|---|
| `TENCENTCLOUD_SECRET_ID` / `TENCENTCLOUD_SECRET_KEY` | 是 | – | [访问密钥](https://console.cloud.tencent.com/cam/capi) |
| `TENCENTCLOUD_REGION` | 否 | `ap-guangzhou` | AGS 地域 |
| `ROLE_ARN` | 是 | – | AGS 拉取镜像时扮演的角色。`IMAGE_REGISTRY_TYPE` 为 `personal` 或 `enterprise` 时必填 |
| `IMAGE` | 否 | `ccr.ccs.tencentyun.com/ags-image/sandbox-code:latest` | 沙箱镜像 |
| `IMAGE_REGISTRY_TYPE` | 否 | `personal` | `personal`（CCR）或 `enterprise`（TCR） |
| `PORT` | 否 | `49999` | 镜像监听端口。另外还会暴露 envd 的 `49983`，见[在沙箱内确认](#在沙箱内确认) |
| `PROBE_PATH` | 否 | `/health` | 该端口上的就绪探针路径 |
| `COMMAND` / `ARGS` | 否 | `/init`、`sleep,infinity` | 逗号分隔。`custom` 类型工具的 `Command` 为必填；使用自有镜像时一并调整。写成 `ARGS=`（留空）则不传 `Args` |
| `CPU` / `MEMORY` | 否 | `2`、`2Gi` | 沙箱 CPU 与内存 |
| `TOOL_DISK` | 否 | `10Gi` | 创建工具时声明的系统盘 |
| `INSTANCE_DISK` | 否 | `20Gi` | 启动沙箱时声明的系统盘 |
| `INSTANCE_TIMEOUT` | 否 | `30m` | 沙箱超时后自动回收 |

`TOOL_DISK` 与 `INSTANCE_DISK` 不能超过账号在该地域的系统盘上限，见[可选规格与配额](#可选规格与配额)。

## 运行

默认值为 10Gi 的工具系统盘和 20Gi 的沙箱系统盘，都在新账号 20Gi 的单盘上限之内，因此可以直接运行。若账号上限低于默认值，或想用其他档位，请把 `TOOL_DISK`、`INSTANCE_DISK` 调整到上限以内，否则接口会返回超限报错。

```bash
cp .env.example .env    # 填写凭证
make setup              # 可选：提前安装依赖（make run 也会自动安装）
make run                # 创建工具和两个沙箱
make cleanup            # 停止两个沙箱并删除工具
```

不使用 `uv`：

```bash
pip install "tencentcloud-sdk-python-common>=3.1.32"
python3 scripts/run.py
python3 scripts/cleanup.py
```

### 重复运行与 `.state/`

`make run` 把工具 ID 及其地域记录在 `.state/`（已加入 git 忽略）；`make cleanup` 会停止该工具下的所有沙箱、删除工具并清空 `.state/`。

- 再次执行 `make run` 前先执行 `make cleanup`，上一次中途失败时也一样：工具以及已经启动的沙箱仍然存在。只要 `.state/` 里记录的工具还能启动沙箱，`make run` 就会停下并提示先执行 `make cleanup`，不会丢失对它的追踪。
- 处于 `FAILED` 的工具（例如镜像拉取失败）会在下一次 `make run` 时自动删除并重建。
- `.state/` 只属于创建它的地域。切换地域前，请先用原来的 `TENCENTCLOUD_REGION` 执行 `make cleanup`。
- `make run` 在创建任何资源前，会先按可选规格校验 `TOOL_DISK` 和 `INSTANCE_DISK`；账号上限由接口校验。

## 预期输出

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

`DescribeSandboxInstanceList` 以 MiB 回显沙箱的 `Resources.Storage`（`10Gi` 为 `10240Mi`，`20Gi` 为 `20480Mi`），而 `DescribeSandboxToolList` 按声明值返回工具的取值（`10Gi`）。示例已把沙箱的取值换算回 GiB 便于阅读。

## 在沙箱内确认

用你平时的方式连上沙箱（控制台终端，或 E2B SDK 等数据面客户端），查看根分区。E2B SDK 通过 `49983` 端口上的 envd 执行命令和文件操作，因此示例在镜像端口之外也暴露了该端口；自己编写 `CreateSandboxTool` 请求时也要一并声明。

```bash
df -h /
```

```text
Filesystem      Size  Used Avail Use% Mounted on
overlay2        9.8G   16M  9.3G   1% /
```

声明 20Gi 的沙箱在这里显示为 `20G`。`df` 显示的值会比声明值略小，因为文件系统本身要占用元数据并预留部分块，差两三个百分点属正常现象。

## 可选规格与配额

`Resources.Storage` 只接受 `<正整数>Gi`，例如 `20Gi`；`G`、`Mi`、`Ti` 等其他单位会被拒绝。

| 项目 | 取值 |
|---|---|
| 可选规格 | `1Gi`–`100Gi` 按 1Gi 递增；`105Gi`–`300Gi` 按 5Gi 递增；另有 `128Gi`、`256Gi` |
| 平台单盘上限 | 300Gi |
| 账号上限 | 按账号、按地域计算。新账号每块盘默认 20Gi，需要更大容量请提交配额提升申请（最大 300Gi） |

示例默认使用 10Gi 和 20Gi，都在新账号 20Gi 的单盘上限之内，因此无需调整即可运行。请求值超过账号上限时，接口会拒绝请求，并在报错中给出本账号的实际上限与可选规格。

## API 请求

`CreateSandboxTool` 请求体。工具声明 10Gi，该工具下启动的沙箱如果不另外指定，系统盘就是 10Gi；`custom` 类型工具的 `Command` 为必填。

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

`StartSandboxInstance` 请求体：本次沙箱使用 20Gi。`Resources` 是整体替换，所以 `CPU`、`Memory` 必须与 `Storage` 一起填写。

```json
{
  "ToolId": "sdt-fhvjpb4r",
  "Timeout": "30m",
  "CustomConfiguration": {
    "Resources": { "CPU": "2", "Memory": "2Gi", "Storage": "20Gi" }
  }
}
```

不传 `CustomConfiguration` 即沿用工具配置。

## 常见报错

| 原因 | 错误码 | 报错信息 |
|---|---|---|
| 超过账号上限 | `InvalidParameterValue` | `DiskSize "305Gi" exceeds the system disk limit 300Gi of this account in region ap-guangzhou; allowed: 1-100 (1Gi step), 105-300 (5Gi step), or 128/256 up to 300Gi` |
| 不是可选规格 | `InvalidParameterValue` | `DiskSize must be one of: 1-100 (1Gi step), 105-300 (5Gi step), or 128/256, got "103Gi"` |
| 单位写错 | `InvalidParameterValue` | `DiskSize must be one of: 1-100 (1Gi step), 105-300 (5Gi step), or 128/256, got "50G"` |
| 启动时只传了 `Storage` | `InvalidParameter` | `Resources: CPU is required; Memory is required` |
| 未设置 `ROLE_ARN` | `MissingParameter.RoleArn` | `RoleArn is required when ToolType is custom and CustomConfiguration.ImageRegistryType is one of [enterprise, personal]` |
| 工具一直不是 `ACTIVE` | – | 工具进入 `FAILED`，`StatusReason` 会给出原因，通常是镜像拉取失败或角色没有拉取权限。修复原因后重新执行 `make run`，会自动替换 `FAILED` 的工具 |
| `.state/` 仍记录着上一次运行的工具 | – | `.state/ still tracks SandboxTool <tool-id> (ACTIVE) from a previous run`。先执行 `make cleanup` |
| `.state/` 是在其他地域创建的 | – | `.state/ holds resources created in <region>, but TENCENTCLOUD_REGION is ...`。先用该地域执行 `make cleanup` |

第一行报错中的上限是发起请求的账号的上限：新账号在该位置显示 `20Gi`，而不是 `300Gi`。

容量相关的几行是直接调用接口时的返回。`make run` 会先校验单位和可选规格，因此 `305Gi`、`103Gi`、`50G` 这类取值会在创建任何资源前以 `is not a supported size` 或 `use a positive integer with the Gi suffix` 停止；属于可选规格但超过账号上限的取值，仍由接口拒绝。没有错误码的行由示例自身报出。

## 清理

`make cleanup` 会先停止该工具下所有沙箱，再删除工具。沙箱在 `INSTANCE_TIMEOUT` 后也会自动停止，但工具需要手动删除。`.state/` 中没有工具时，`make cleanup` 只会清空 `.state/`。
