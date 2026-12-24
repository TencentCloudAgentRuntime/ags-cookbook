package test_test

import (
	"context"
	"strings"
	"testing"

	toolcode "github.com/TencentCloudAgentRuntime/ags-go-sdk/tool/code"
)

// TestRunCode_Python_Basic 测试 Python 基本算术运算
func TestRunCode_Python_Basic(t *testing.T) {
	sb := newSandbox(t)

	// 创建独立的 Python 上下文
	ctxObj, err := sb.Code.CreateCodeContext(context.TODO(), &toolcode.CreateCodeContextConfig{
		Language: "python",
	})
	if err != nil {
		t.Fatalf("CreateCodeContext error: %v", err)
	}

	opts := &toolcode.RunCodeConfig{ContextId: ctxObj.Id}
	code := "x = 10\ny = 20\nsumResult = x + y\nprint(f'Sum: {sumResult}')"
	exec, err := sb.Code.RunCode(context.TODO(), code, opts, nil)
	if err != nil {
		t.Fatalf("Python RunCode error: %v", err)
	}
	if exec.Error != nil {
		t.Fatalf("Python execution error: %+v", exec.Error)
	}
	// 验证输出包含预期结果
	found := false
	for _, line := range exec.Logs.Stdout {
		if strings.Contains(line, "Sum: 30") {
			found = true
			break
		}
	}
	if !found {
		t.Fatalf("expected stdout to contain 'Sum: 30', got: %v", exec.Logs.Stdout)
	}
}

// TestRunCode_Python_List 测试 Python 列表操作
func TestRunCode_Python_List(t *testing.T) {
	sb := newSandbox(t)

	// 创建独立的 Python 上下文
	ctxObj, err := sb.Code.CreateCodeContext(context.TODO(), &toolcode.CreateCodeContextConfig{
		Language: "python",
	})
	if err != nil {
		t.Fatalf("CreateCodeContext error: %v", err)
	}

	opts := &toolcode.RunCodeConfig{ContextId: ctxObj.Id}
	code := "numbers = [1, 2, 3, 4, 5]\ntotal = sum(numbers)\nprint(f'Total: {total}')"
	exec, err := sb.Code.RunCode(context.TODO(), code, opts, nil)
	if err != nil {
		t.Fatalf("Python list test error: %v", err)
	}
	if exec.Error != nil {
		t.Fatalf("Python execution error: %+v", exec.Error)
	}
	found := false
	for _, line := range exec.Logs.Stdout {
		if strings.Contains(line, "Total: 15") {
			found = true
			break
		}
	}
	if !found {
		t.Fatalf("expected stdout to contain 'Total: 15', got: %v", exec.Logs.Stdout)
	}
}

// TestRunCode_Python_Dictionary 测试 Python 字典操作
func TestRunCode_Python_Dictionary(t *testing.T) {
	sb := newSandbox(t)

	// 创建独立的 Python 上下文
	ctxObj, err := sb.Code.CreateCodeContext(context.TODO(), &toolcode.CreateCodeContextConfig{
		Language: "python",
	})
	if err != nil {
		t.Fatalf("CreateCodeContext error: %v", err)
	}

	opts := &toolcode.RunCodeConfig{ContextId: ctxObj.Id}
	code := "person = {'name': 'Alice', 'age': 30}\nprint(f\"{person['name']} is {person['age']} years old\")"
	exec, err := sb.Code.RunCode(context.TODO(), code, opts, nil)
	if err != nil {
		t.Fatalf("Python dict test error: %v", err)
	}
	if exec.Error != nil {
		t.Fatalf("Python execution error: %+v", exec.Error)
	}
	found := false
	for _, line := range exec.Logs.Stdout {
		if strings.Contains(line, "Alice is 30 years old") {
			found = true
			break
		}
	}
	if !found {
		t.Fatalf("expected stdout to contain 'Alice is 30 years old', got: %v", exec.Logs.Stdout)
	}
}

// TestRunCode_Python_Function 测试 Python 函数定义和调用
func TestRunCode_Python_Function(t *testing.T) {
	sb := newSandbox(t)

	// 创建独立的 Python 上下文
	ctxObj, err := sb.Code.CreateCodeContext(context.TODO(), &toolcode.CreateCodeContextConfig{
		Language: "python",
	})
	if err != nil {
		t.Fatalf("CreateCodeContext error: %v", err)
	}

	opts := &toolcode.RunCodeConfig{ContextId: ctxObj.Id}
	code := `def greet(name):
    return f"Hello, {name}!"

greeting = greet("World")
print(greeting)`
	exec, err := sb.Code.RunCode(context.TODO(), code, opts, nil)
	if err != nil {
		t.Fatalf("Python function test error: %v", err)
	}
	if exec.Error != nil {
		t.Fatalf("Python execution error: %+v", exec.Error)
	}
	found := false
	for _, line := range exec.Logs.Stdout {
		if strings.Contains(line, "Hello, World!") {
			found = true
			break
		}
	}
	if !found {
		t.Fatalf("expected stdout to contain 'Hello, World!', got: %v", exec.Logs.Stdout)
	}
}

// TestRunCode_Python_Loop 测试 Python 循环
func TestRunCode_Python_Loop(t *testing.T) {
	sb := newSandbox(t)

	// 创建独立的 Python 上下文
	ctxObj, err := sb.Code.CreateCodeContext(context.TODO(), &toolcode.CreateCodeContextConfig{
		Language: "python",
	})
	if err != nil {
		t.Fatalf("CreateCodeContext error: %v", err)
	}

	opts := &toolcode.RunCodeConfig{ContextId: ctxObj.Id}
	code := `count = 0
for i in range(1, 6):
    count += i
print(f"Count: {count}")`
	exec, err := sb.Code.RunCode(context.TODO(), code, opts, nil)
	if err != nil {
		t.Fatalf("Python loop test error: %v", err)
	}
	if exec.Error != nil {
		t.Fatalf("Python execution error: %+v", exec.Error)
	}
	found := false
	for _, line := range exec.Logs.Stdout {
		if strings.Contains(line, "Count: 15") {
			found = true
			break
		}
	}
	if !found {
		t.Fatalf("expected stdout to contain 'Count: 15', got: %v", exec.Logs.Stdout)
	}
}

// TestRunCode_Python_Context 测试 Python 在上下文中执行
func TestRunCode_Python_Context(t *testing.T) {
	sb := newSandbox(t)

	// 创建 Python 上下文
	ctxObj, err := sb.Code.CreateCodeContext(context.TODO(), &toolcode.CreateCodeContextConfig{
		Language: "python",
	})
	if err != nil {
		t.Fatalf("CreateCodeContext error: %v", err)
	}
	if ctxObj.Id == "" {
		t.Fatalf("invalid context: %+v", ctxObj)
	}

	// 第一次执行：定义变量
	opts := &toolcode.RunCodeConfig{ContextId: ctxObj.Id}
	exec1, err := sb.Code.RunCode(context.TODO(), "x = 100", opts, nil)
	if err != nil {
		t.Fatalf("First execution error: %v", err)
	}
	if exec1.Error != nil {
		t.Fatalf("First execution runtime error: %+v", exec1.Error)
	}

	// 第二次执行：使用之前定义的变量
	exec2, err := sb.Code.RunCode(context.TODO(), "print(f'x is {x}')", opts, nil)
	if err != nil {
		t.Fatalf("Second execution error: %v", err)
	}
	if exec2.Error != nil {
		t.Fatalf("Second execution runtime error: %+v", exec2.Error)
	}

	found := false
	for _, line := range exec2.Logs.Stdout {
		if strings.Contains(line, "x is 100") {
			found = true
			break
		}
	}
	if !found {
		t.Fatalf("expected stdout to contain 'x is 100', got: %v", exec2.Logs.Stdout)
	}
}

// TestRunCode_Python_Import 测试 Python 导入标准库
func TestRunCode_Python_Import(t *testing.T) {
	sb := newSandbox(t)

	// 创建独立的 Python 上下文
	ctxObj, err := sb.Code.CreateCodeContext(context.TODO(), &toolcode.CreateCodeContextConfig{
		Language: "python",
	})
	if err != nil {
		t.Fatalf("CreateCodeContext error: %v", err)
	}

	opts := &toolcode.RunCodeConfig{ContextId: ctxObj.Id}
	code := `import math
sqrtResult = math.sqrt(16)
print(f"Square root of 16 is {sqrtResult}")`
	exec, err := sb.Code.RunCode(context.TODO(), code, opts, nil)
	if err != nil {
		t.Fatalf("Python import test error: %v", err)
	}
	if exec.Error != nil {
		t.Fatalf("Python execution error: %+v", exec.Error)
	}
	found := false
	for _, line := range exec.Logs.Stdout {
		if strings.Contains(line, "Square root of 16 is 4") {
			found = true
			break
		}
	}
	if !found {
		t.Fatalf("expected stdout to contain 'Square root of 16 is 4', got: %v", exec.Logs.Stdout)
	}
}
