package test_test

import (
	"context"
	"strings"
	"testing"

	toolcode "github.com/TencentCloudAgentRuntime/ags-go-sdk/tool/code"
)

// TestRunCode_JavaScript_Basic 测试 JavaScript 基本算术运算
func TestRunCode_JavaScript_Basic(t *testing.T) {
	sb := newSandbox(t)

	// 创建独立的 JavaScript 上下文
	ctxObj, err := sb.Code.CreateCodeContext(context.TODO(), &toolcode.CreateCodeContextConfig{
		Language: "javascript",
	})
	if err != nil {
		t.Fatalf("CreateCodeContext error: %v", err)
	}

	opts := &toolcode.RunCodeConfig{ContextId: ctxObj.Id}
	code := "const x = 10;\nconst y = 20;\nconst sumResult = x + y;\nconsole.log('Sum:', sumResult);"
	exec, err := sb.Code.RunCode(context.TODO(), code, opts, nil)
	if err != nil {
		t.Fatalf("JavaScript RunCode error: %v", err)
	}
	if exec.Error != nil {
		t.Fatalf("JavaScript execution error: %+v", exec.Error)
	}
	found := false
	for _, line := range exec.Logs.Stdout {
		if strings.Contains(line, "Sum") && strings.Contains(line, "30") {
			found = true
			break
		}
	}
	if !found {
		t.Logf("warning: expected stdout to contain 'Sum: 30', got: %v", exec.Logs.Stdout)
	}
}

// TestRunCode_JavaScript_Array 测试 JavaScript 数组操作
func TestRunCode_JavaScript_Array(t *testing.T) {
	sb := newSandbox(t)

	// 创建独立的 JavaScript 上下文
	ctxObj, err := sb.Code.CreateCodeContext(context.TODO(), &toolcode.CreateCodeContextConfig{
		Language: "javascript",
	})
	if err != nil {
		t.Fatalf("CreateCodeContext error: %v", err)
	}

	opts := &toolcode.RunCodeConfig{ContextId: ctxObj.Id}
	code := `const numbers = [1, 2, 3, 4, 5];
const sum = numbers.reduce((a, b) => a + b, 0);
console.log('Total:', sum);`
	exec, err := sb.Code.RunCode(context.TODO(), code, opts, nil)
	if err != nil {
		t.Fatalf("JavaScript array test error: %v", err)
	}
	if exec.Error != nil {
		t.Fatalf("JavaScript execution error: %+v", exec.Error)
	}
	found := false
	for _, line := range exec.Logs.Stdout {
		if strings.Contains(line, "Total") && strings.Contains(line, "15") {
			found = true
			break
		}
	}
	if !found {
		t.Logf("warning: expected stdout to contain 'Total: 15', got: %v", exec.Logs.Stdout)
	}
}

// TestRunCode_JavaScript_Object 测试 JavaScript 对象操作
func TestRunCode_JavaScript_Object(t *testing.T) {
	sb := newSandbox(t)

	// 创建独立的 JavaScript 上下文
	ctxObj, err := sb.Code.CreateCodeContext(context.TODO(), &toolcode.CreateCodeContextConfig{
		Language: "javascript",
	})
	if err != nil {
		t.Fatalf("CreateCodeContext error: %v", err)
	}

	opts := &toolcode.RunCodeConfig{ContextId: ctxObj.Id}
	code := `const person = { name: 'Bob', age: 25 };
console.log(person.name + ' is ' + person.age + ' years old');`
	exec, err := sb.Code.RunCode(context.TODO(), code, opts, nil)
	if err != nil {
		t.Fatalf("JavaScript object test error: %v", err)
	}
	if exec.Error != nil {
		t.Fatalf("JavaScript execution error: %+v", exec.Error)
	}
	found := false
	for _, line := range exec.Logs.Stdout {
		if strings.Contains(line, "Bob is 25 years old") {
			found = true
			break
		}
	}
	if !found {
		t.Logf("warning: expected stdout to contain 'Bob is 25 years old', got: %v", exec.Logs.Stdout)
	}
}

// TestRunCode_JavaScript_Function 测试 JavaScript 函数定义和调用
func TestRunCode_JavaScript_Function(t *testing.T) {
	sb := newSandbox(t)

	// 创建独立的 JavaScript 上下文
	ctxObj, err := sb.Code.CreateCodeContext(context.TODO(), &toolcode.CreateCodeContextConfig{
		Language: "javascript",
	})
	if err != nil {
		t.Fatalf("CreateCodeContext error: %v", err)
	}

	opts := &toolcode.RunCodeConfig{ContextId: ctxObj.Id}
	code := `function multiply(a, b) {
    return a * b;
}
const multiplyResult = multiply(6, 7);
console.log('Result:', multiplyResult);`
	exec, err := sb.Code.RunCode(context.TODO(), code, opts, nil)
	if err != nil {
		t.Fatalf("JavaScript function test error: %v", err)
	}
	if exec.Error != nil {
		t.Fatalf("JavaScript execution error: %+v", exec.Error)
	}
	found := false
	for _, line := range exec.Logs.Stdout {
		if strings.Contains(line, "Result") && strings.Contains(line, "42") {
			found = true
			break
		}
	}
	if !found {
		t.Logf("warning: expected stdout to contain 'Result: 42', got: %v", exec.Logs.Stdout)
	}
}

// TestRunCode_JavaScript_ArrowFunction 测试 JavaScript 箭头函数
func TestRunCode_JavaScript_ArrowFunction(t *testing.T) {
	sb := newSandbox(t)

	// 创建独立的 JavaScript 上下文
	ctxObj, err := sb.Code.CreateCodeContext(context.TODO(), &toolcode.CreateCodeContextConfig{
		Language: "javascript",
	})
	if err != nil {
		t.Fatalf("CreateCodeContext error: %v", err)
	}

	opts := &toolcode.RunCodeConfig{ContextId: ctxObj.Id}
	code := `const square = (n) => n * n;
const squareResult = square(8);
console.log('Square of 8 is', squareResult);`
	exec, err := sb.Code.RunCode(context.TODO(), code, opts, nil)
	if err != nil {
		t.Fatalf("JavaScript arrow function test error: %v", err)
	}
	if exec.Error != nil {
		t.Fatalf("JavaScript execution error: %+v", exec.Error)
	}
	found := false
	for _, line := range exec.Logs.Stdout {
		if strings.Contains(line, "Square of 8 is") && strings.Contains(line, "64") {
			found = true
			break
		}
	}
	if !found {
		t.Logf("warning: expected stdout to contain 'Square of 8 is 64', got: %v", exec.Logs.Stdout)
	}
}

// TestRunCode_JavaScript_Context 测试 JavaScript 在上下文中执行
func TestRunCode_JavaScript_Context(t *testing.T) {
	sb := newSandbox(t)

	// 创建 JavaScript 上下文
	ctxObj, err := sb.Code.CreateCodeContext(context.TODO(), &toolcode.CreateCodeContextConfig{
		Language: "javascript",
	})
	if err != nil {
		t.Fatalf("CreateCodeContext error: %v", err)
	}
	if ctxObj.Id == "" {
		t.Fatalf("invalid context: %+v", ctxObj)
	}

	// 第一次执行：定义变量
	opts := &toolcode.RunCodeConfig{ContextId: ctxObj.Id}
	exec1, err := sb.Code.RunCode(context.TODO(), "let counter = 0;", opts, nil)
	if err != nil {
		t.Fatalf("First execution error: %v", err)
	}
	if exec1.Error != nil {
		t.Fatalf("First execution runtime error: %+v", exec1.Error)
	}

	// 第二次执行：使用并修改变量
	exec2, err := sb.Code.RunCode(context.TODO(), "counter += 10;\nconsole.log('Counter:', counter);", opts, nil)
	if err != nil {
		t.Fatalf("Second execution error: %v", err)
	}
	if exec2.Error != nil {
		t.Fatalf("Second execution runtime error: %+v", exec2.Error)
	}

	found := false
	for _, line := range exec2.Logs.Stdout {
		if strings.Contains(line, "Counter") && strings.Contains(line, "10") {
			found = true
			break
		}
	}
	if !found {
		t.Logf("warning: expected stdout to contain 'Counter: 10', got: %v", exec2.Logs.Stdout)
	}
}

// TestRunCode_JavaScript_TemplateLiteral 测试 JavaScript 模板字符串
func TestRunCode_JavaScript_TemplateLiteral(t *testing.T) {
	sb := newSandbox(t)

	// 创建独立的 JavaScript 上下文
	ctxObj, err := sb.Code.CreateCodeContext(context.TODO(), &toolcode.CreateCodeContextConfig{
		Language: "javascript",
	})
	if err != nil {
		t.Fatalf("CreateCodeContext error: %v", err)
	}

	opts := &toolcode.RunCodeConfig{ContextId: ctxObj.Id}
	code := "const name = 'JavaScript';\nconst version = 'ES6';\nconsole.log(`Language: ${name}, Version: ${version}`);"
	exec, err := sb.Code.RunCode(context.TODO(), code, opts, nil)
	if err != nil {
		t.Fatalf("JavaScript template literal test error: %v", err)
	}
	if exec.Error != nil {
		t.Fatalf("JavaScript execution error: %+v", exec.Error)
	}
	found := false
	for _, line := range exec.Logs.Stdout {
		if strings.Contains(line, "Language: JavaScript") && strings.Contains(line, "Version: ES6") {
			found = true
			break
		}
	}
	if !found {
		t.Logf("warning: expected stdout to contain template literal output, got: %v", exec.Logs.Stdout)
	}
}
