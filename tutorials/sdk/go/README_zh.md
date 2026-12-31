# AGS Go SDK 示例

本目录包含 AGS (Agent Sandbox) Go SDK 的使用示例。

## 环境准备

### 1. 设置环境变量

```bash
export TENCENTCLOUD_SECRET_ID="your-secret-id"
export TENCENTCLOUD_SECRET_KEY="your-secret-key"
```

### 2. 安装依赖

```bash
go mod tidy
```

## 示例列表

| 示例函数 | 说明 |
|---------|------|
| `Example_createSandbox` | 创建沙箱并获取客户端 |
| `Example_runCode_basic` | 运行代码（基础） |
| `Example_runCode_withContext` | 运行代码（持久化上下文） |
| `Example_runCode_onOutput` | 运行代码（实时输出回调） |
| `Example_filesystem_ops` | 文件系统操作（读/写/列/查/删/改名/建目录） |
| `Example_command_run` | 命令执行（前台运行） |
| `Example_command_background` | 命令执行（后台运行 + 等待） |
| `Example_command_signals` | 命令执行（发送输入与信号） |
| `Example_command_list` | 列出运行中进程 |
| `Example_core_ops` | 直接使用 core 列表/连接/销毁 |
| [`TestKernelSettings`](sysctl_test.go) | 通过云 API 创建实例，用 AGS Go SDK 接入并验证内核参数 |

## 非 root 沙箱内核参数

本例用腾讯云 Go SDK 的 `StartSandboxInstance` 传入 `Metadata`，再用 `ags-go-sdk` 的 `core.Connect` 接入。两个键分别控制单进程内存映射区域数和每个真实用户 ID 的 inotify 监听数。参数仅在新建实例时生效。

1. 在上海地域按[探针配置](../e2b/e2b_sysctl.ipynb#环境配置)准备专用 Custom 工具。只需复用 Node.js 探针，无需 E2B 密钥。
2. 按上文设置腾讯云凭证。临时凭证还需设置 `TENCENTCLOUD_SESSION_TOKEN`。账号需具备启动实例、获取令牌和停止实例权限。
3. 在本目录运行以下命令。示例会创建一个计费实例，检查后立即停止。未指定工具 ID 时跳过测试。

```bash
export AGS_SYSCTL_TOOL_ID="替换为探针工具 ID"
go test -count=1 -v -run '^TestKernelSettings$'
```

预期输出包含 `PID:1`、非零的 UID 和 EUID、`Maps:1048576 Watches:1048577` 和 `PASS`。完成后请删除专用工具。另见[云 API 请求示例](../../yunapi/python/sysctl.ipynb)。

## 运行示例

```bash
go test -v -run Example_createSandbox
go test -v -run Example_runCode_basic
# 或运行所有示例
go test -v
```

## 核心功能

### 1. 创建沙箱

```go
sb, err := sandboxcode.Create(ctx, "code-interpreter-v1", sandboxcode.WithClient(client))
defer func() { _ = sb.Kill(ctx) }()
```

### 2. 运行代码

```go
exec, err := sb.Code.RunCode(ctx, "print('hello')", nil, nil)
```

### 3. 文件操作

```go
// 写文件
sb.Files.Write(ctx, "/home/user/demo.txt", bytes.NewBufferString("hello"), nil)

// 读文件
r, err := sb.Files.Read(ctx, "/home/user/demo.txt", nil)
```

### 4. 命令执行

```go
res, err := sb.Commands.Run(ctx, "echo hello", nil, nil)
```

## 依赖

- `github.com/TencentCloudAgentRuntime/ags-go-sdk` - AGS Go SDK
- `github.com/tencentcloud/tencentcloud-sdk-go` - 腾讯云 SDK
