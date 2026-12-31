# AGS Go SDK Examples

This directory contains usage examples for the AGS (Agent Sandbox) Go SDK.

## Environment Setup

### 1. Set Environment Variables

```bash
export TENCENTCLOUD_SECRET_ID="your-secret-id"
export TENCENTCLOUD_SECRET_KEY="your-secret-key"
```

### 2. Install Dependencies

```bash
go mod tidy
```

## Example List

| Example Function | Description |
|-----------------|-------------|
| `Example_createSandbox` | Create sandbox and get client |
| `Example_runCode_basic` | Run code (basic) |
| `Example_runCode_withContext` | Run code (persistent context) |
| `Example_runCode_onOutput` | Run code (real-time output callback) |
| `Example_filesystem_ops` | File system operations (read/write/list/find/delete/rename/mkdir) |
| `Example_command_run` | Command execution (foreground) |
| `Example_command_background` | Command execution (background + wait) |
| `Example_command_signals` | Command execution (send input and signals) |
| `Example_command_list` | List running processes |
| `Example_core_ops` | Direct use of core list/connect/destroy |
| [`TestKernelSettings`](sysctl_test.go) | Create via Cloud API, connect with the AGS Go SDK and check kernel settings |

## Non-root sandbox kernel settings

Pass `Metadata` to the Tencent Cloud Go SDK's `StartSandboxInstance`, then use `core.Connect` from `ags-go-sdk`. The two keys set memory map areas per process and inotify watches per real user ID. Create a new instance to apply changes.

1. Prepare a dedicated Custom tool in Shanghai using the [Node.js probe](../e2b/e2b_sysctl_en.ipynb#environment-setup). No E2B key is needed.
2. Set the Tencent Cloud credentials above. For temporary credentials also set `TENCENTCLOUD_SESSION_TOKEN`. Allow instance start, token acquisition and instance stop.
3. Run the following commands from this directory. This creates one billable sandbox and stops it after the check. The test skips if no tool ID is set.

```bash
export AGS_SYSCTL_TOOL_ID="replace-with-probe-tool-id"
go test -count=1 -v -run '^TestKernelSettings$'
```

Expect `PID:1`, nonzero UID and EUID, `Maps:1048576 Watches:1048577` and `PASS`. Remove the dedicated tool after testing. See also the [Cloud API request example (Chinese)](../../yunapi/python/sysctl.ipynb).

## Running Examples

```bash
go test -v -run Example_createSandbox
go test -v -run Example_runCode_basic
# Or run all examples
go test -v
```

## Core Features

### 1. Create Sandbox

```go
sb, err := sandboxcode.Create(ctx, "code-interpreter-v1", sandboxcode.WithClient(client))
defer func() { _ = sb.Kill(ctx) }()
```

### 2. Run Code

```go
exec, err := sb.Code.RunCode(ctx, "print('hello')", nil, nil)
```

### 3. File Operations

```go
// Write file
sb.Files.Write(ctx, "/home/user/demo.txt", bytes.NewBufferString("hello"), nil)

// Read file
r, err := sb.Files.Read(ctx, "/home/user/demo.txt", nil)
```

### 4. Command Execution

```go
res, err := sb.Commands.Run(ctx, "echo hello", nil, nil)
```

## Dependencies

- `github.com/TencentCloudAgentRuntime/ags-go-sdk` - AGS Go SDK
- `github.com/tencentcloud/tencentcloud-sdk-go` - Tencent Cloud SDK
