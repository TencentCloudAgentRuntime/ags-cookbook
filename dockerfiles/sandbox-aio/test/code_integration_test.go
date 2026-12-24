package test_test

import (
	"context"
	"strings"
	"testing"
	"time"

	toolcode "github.com/TencentCloudAgentRuntime/ags-go-sdk/tool/code"
)

func TestRunCode_Integration_Hello(t *testing.T) {
	sb := newSandbox(t)

	exec, err := sb.Code.RunCode(context.TODO(), "print(\"hello\")", nil, nil)
	if err != nil {
		t.Fatalf("RunCode error: %v", err)
	}
	requireOutput(t, exec, "hello")
}

func TestRunCode_Integration_WithLanguage(t *testing.T) {
	sb := newSandbox(t)

	opts := &toolcode.RunCodeConfig{Language: "python"}
	exec, err := sb.Code.RunCode(context.TODO(), "x=1+2\nprint(x)", opts, nil)
	if err != nil {
		t.Fatalf("RunCode with language error: %v", err)
	}
	requireOutput(t, exec, "3")
}

func TestRunCode_Integration_LanguageAndContextConflict(t *testing.T) {
	sb := newSandbox(t)

	// 先创建一个上下文
	ctxObj, err := sb.Code.CreateCodeContext(context.TODO(), nil)
	if err != nil {
		t.Fatalf("CreateCodeContext error: %v", err)
	}
	if ctxObj.Id == "" {
		t.Fatalf("invalid context: %+v", ctxObj)
	}

	// 同时提供 Language 与 ContextId，应命中客户端参数校验错误
	opts := &toolcode.RunCodeConfig{Language: "python", ContextId: ctxObj.Id}
	_, err = sb.Code.RunCode(context.TODO(), "print('conflict')", opts, nil)
	if err == nil || !strings.Contains(err.Error(), "cannot use RunCode with both contextId and language") {
		t.Fatalf("expected conflict error, got: %v", err)
	}
}

func TestCreateCodeContext_Integration_WithOptions(t *testing.T) {
	sb := newSandbox(t)

	req := &toolcode.CreateCodeContextConfig{
		Cwd:      "/tmp",
		Language: "python",
	}
	ctxObj, err := sb.Code.CreateCodeContext(context.TODO(), req)
	if err != nil {
		t.Fatalf("CreateCodeContext error: %v", err)
	}
	if ctxObj == nil || ctxObj.Id == "" {
		t.Fatalf("invalid context returned: %+v", ctxObj)
	}
	if ctxObj.Language != req.Language {
		t.Fatalf("unexpected language: %q", ctxObj.Language)
	}
}

func TestRunCode_Integration_WithContextIdFlow(t *testing.T) {
	sb := newSandbox(t)

	// 先创建上下文
	ctxObj, err := sb.Code.CreateCodeContext(context.TODO(), &toolcode.CreateCodeContextConfig{
		Language: "python",
	})
	if err != nil {
		t.Fatalf("CreateCodeContext error: %v", err)
	}
	if ctxObj.Id == "" {
		t.Fatalf("invalid context: %+v", ctxObj)
	}

	// 使用 ContextId 执行（不再提供 Language）
	opts := &toolcode.RunCodeConfig{ContextId: ctxObj.Id}
	exec, err := sb.Code.RunCode(context.TODO(), "print('ctx-ok')", opts, nil)
	if err != nil {
		t.Fatalf("RunCode with contextId error: %v", err)
	}
	requireOutput(t, exec, "ctx-ok")
	// 若服务端返回执行计数，验证其为正
	if exec.ExecutionCount != nil && *exec.ExecutionCount < 0 {
		t.Fatalf("invalid execution count: %v", *exec.ExecutionCount)
	}
}

func TestRunCode_Integration_WithEnvVars(t *testing.T) {
	sb := newSandbox(t)

	opts := &toolcode.RunCodeConfig{
		Language: "python",
		Envs: map[string]string{
			"FOO": "BAR",
		},
	}
	code := "import os\nprint(os.getenv('FOO',''))"
	exec, err := sb.Code.RunCode(context.TODO(), code, opts, nil)
	if err != nil {
		t.Fatalf("RunCode with env vars error: %v", err)
	}
	requireOutput(t, exec, "BAR")
}

func TestRunCode_Integration_RuntimeError(t *testing.T) {
	sb := newSandbox(t)

	opts := &toolcode.RunCodeConfig{Language: "python"}
	// 制造运行时错误（ZeroDivisionError）
	exec, err := sb.Code.RunCode(context.TODO(), "print(1/0)", opts, nil)
	if err != nil {
		t.Fatalf("RunCode request error (expected runtime error in payload): %v", err)
	}
	// 允许两种通路：服务以 error 事件体现，或在 stderr 中体现
	if exec.Error == nil && len(exec.Logs.Stderr) == 0 {
		t.Fatalf("expected runtime error present (error or stderr), got: %+v", exec)
	}
}

func requireOutput(t *testing.T, exec *toolcode.Execution, want string) {
	t.Helper()
	if exec == nil || exec.Error != nil {
		t.Fatalf("execution failed: %+v", exec)
	}
	output := strings.Join(exec.Logs.Stdout, "")
	for _, result := range exec.Results {
		if result.Text != nil {
			output += "\n" + *result.Text
		}
	}
	if !strings.Contains(output, want) {
		t.Fatalf("expected %q in output, got %q", want, output)
	}
}

func TestCreateCodeContext_WorkingDirectory(t *testing.T) {
	sb := newSandbox(t)
	for _, tc := range []struct{ language, code string }{
		{"javascript", "console.log(process.cwd())"},
		{"typescript", "console.log(process.cwd())"},
		{"bash", "pwd"},
	} {
		t.Run(tc.language, func(t *testing.T) {
			ctx := ctxWithTimeout(t, 60*time.Second)
			req := &toolcode.CreateCodeContextConfig{Language: tc.language, Cwd: "/tmp"}
			obj, err := sb.Code.CreateCodeContext(ctx, req)
			if err != nil || obj == nil || obj.Id == "" {
				t.Fatalf("CreateCodeContext: %+v, %v", obj, err)
			}
			exec, err := sb.Code.RunCode(ctx, tc.code, &toolcode.RunCodeConfig{ContextId: obj.Id}, nil)
			if err != nil {
				t.Fatal(err)
			}
			requireOutput(t, exec, req.Cwd)
		})
	}
}
