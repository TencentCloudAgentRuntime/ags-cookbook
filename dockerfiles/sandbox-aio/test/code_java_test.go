package test_test

import (
	"context"
	"strings"
	"testing"

	toolcode "github.com/TencentCloudAgentRuntime/ags-go-sdk/tool/code"
)

// TestRunCode_Java_Basic 测试 Java 基本算术运算
func TestRunCode_Java_Basic(t *testing.T) {
	sb := newSandbox(t)

	opts := &toolcode.RunCodeConfig{Language: "java"}
	code := "int x = 10;\nint y = 20;\nint sumResult = x + y;\nSystem.out.println(\"Sum: \" + sumResult);"
	exec, err := sb.Code.RunCode(context.TODO(), code, opts, nil)
	if err != nil {
		t.Fatalf("Java RunCode error: %v", err)
	}
	if exec.Error != nil {
		t.Fatalf("Java execution error: %+v", exec.Error)
	}
	found := false
	for _, line := range exec.Logs.Stdout {
		if strings.Contains(line, "Sum: 30") {
			found = true
			break
		}
	}
	if !found {
		t.Logf("warning: expected stdout to contain 'Sum: 30', got: %v", exec.Logs.Stdout)
	}
}

// TestRunCode_Java_Array 测试 Java 数组操作
func TestRunCode_Java_Array(t *testing.T) {
	sb := newSandbox(t)

	opts := &toolcode.RunCodeConfig{Language: "java"}
	code := `int[] numbers = {1, 2, 3, 4, 5};
int sum = 0;
for (int num : numbers) {
    sum += num;
}
System.out.println("Total: " + sum);`
	exec, err := sb.Code.RunCode(context.TODO(), code, opts, nil)
	if err != nil {
		t.Fatalf("Java array test error: %v", err)
	}
	if exec.Error != nil {
		t.Fatalf("Java execution error: %+v", exec.Error)
	}
	found := false
	for _, line := range exec.Logs.Stdout {
		if strings.Contains(line, "Total: 15") {
			found = true
			break
		}
	}
	if !found {
		t.Logf("warning: expected stdout to contain 'Total: 15', got: %v", exec.Logs.Stdout)
	}
}

// TestRunCode_Java_String 测试 Java 字符串操作
func TestRunCode_Java_String(t *testing.T) {
	sb := newSandbox(t)

	opts := &toolcode.RunCodeConfig{Language: "java"}
	code := `String name = "Java";
String version = "17";
String message = String.format("Using %s version %s", name, version);
System.out.println(message);`
	exec, err := sb.Code.RunCode(context.TODO(), code, opts, nil)
	if err != nil {
		t.Fatalf("Java string test error: %v", err)
	}
	if exec.Error != nil {
		t.Fatalf("Java execution error: %+v", exec.Error)
	}
	found := false
	for _, line := range exec.Logs.Stdout {
		if strings.Contains(line, "Using Java version 17") {
			found = true
			break
		}
	}
	if !found {
		t.Logf("warning: expected stdout to contain version info, got: %v", exec.Logs.Stdout)
	}
}

// TestRunCode_Java_Method 测试 Java 方法定义和调用
func TestRunCode_Java_Method(t *testing.T) {
	sb := newSandbox(t)

	opts := &toolcode.RunCodeConfig{Language: "java"}
	code := `public int multiply(int a, int b) {
    return a * b;
}
int productResult = multiply(6, 7);
System.out.println("Result: " + productResult);`
	exec, err := sb.Code.RunCode(context.TODO(), code, opts, nil)
	if err != nil {
		t.Fatalf("Java method test error: %v", err)
	}
	if exec.Error != nil {
		t.Fatalf("Java execution error: %+v", exec.Error)
	}
	found := false
	for _, line := range exec.Logs.Stdout {
		if strings.Contains(line, "Result: 42") {
			found = true
			break
		}
	}
	if !found {
		t.Logf("warning: expected stdout to contain 'Result: 42', got: %v", exec.Logs.Stdout)
	}
}

// TestRunCode_Java_Loop 测试 Java 循环
func TestRunCode_Java_Loop(t *testing.T) {
	sb := newSandbox(t)

	opts := &toolcode.RunCodeConfig{Language: "java"}
	code := `int total = 0;
for (int i = 1; i <= 10; i++) {
    total += i;
}
System.out.println("Total: " + total);`
	exec, err := sb.Code.RunCode(context.TODO(), code, opts, nil)
	if err != nil {
		t.Fatalf("Java loop test error: %v", err)
	}
	if exec.Error != nil {
		t.Fatalf("Java execution error: %+v", exec.Error)
	}
	found := false
	for _, line := range exec.Logs.Stdout {
		if strings.Contains(line, "Total: 55") {
			found = true
			break
		}
	}
	if !found {
		t.Logf("warning: expected stdout to contain 'Total: 55', got: %v", exec.Logs.Stdout)
	}
}

// TestRunCode_Java_Context 测试 Java 在上下文中执行
func TestRunCode_Java_Context(t *testing.T) {
	sb := newSandbox(t)

	// 创建 Java 上下文
	ctxObj, err := sb.Code.CreateCodeContext(context.TODO(), &toolcode.CreateCodeContextConfig{
		Language: "java",
	})
	if err != nil {
		t.Fatalf("CreateCodeContext error: %v", err)
	}
	if ctxObj.Id == "" {
		t.Fatalf("invalid context: %+v", ctxObj)
	}

	// 第一次执行：定义变量
	opts := &toolcode.RunCodeConfig{ContextId: ctxObj.Id}
	exec1, err := sb.Code.RunCode(context.TODO(), "int myNumber = 99;", opts, nil)
	if err != nil {
		t.Fatalf("First execution error: %v", err)
	}
	if exec1.Error != nil {
		t.Fatalf("First execution runtime error: %+v", exec1.Error)
	}

	// 第二次执行：使用之前定义的变量
	exec2, err := sb.Code.RunCode(context.TODO(), "System.out.println(\"Number: \" + myNumber);", opts, nil)
	if err != nil {
		t.Fatalf("Second execution error: %v", err)
	}
	if exec2.Error != nil {
		t.Fatalf("Second execution runtime error: %+v", exec2.Error)
	}

	found := false
	for _, line := range exec2.Logs.Stdout {
		if strings.Contains(line, "Number: 99") {
			found = true
			break
		}
	}
	if !found {
		t.Logf("warning: expected stdout to contain 'Number: 99', got: %v", exec2.Logs.Stdout)
	}
}

// TestRunCode_Java_Conditional 测试 Java 条件语句
func TestRunCode_Java_Conditional(t *testing.T) {
	sb := newSandbox(t)

	opts := &toolcode.RunCodeConfig{Language: "java"}
	code := `int age = 20;
if (age >= 18) {
    System.out.println("Adult");
} else {
    System.out.println("Minor");
}`
	exec, err := sb.Code.RunCode(context.TODO(), code, opts, nil)
	if err != nil {
		t.Fatalf("Java conditional test error: %v", err)
	}
	if exec.Error != nil {
		t.Fatalf("Java execution error: %+v", exec.Error)
	}
	found := false
	for _, line := range exec.Logs.Stdout {
		if strings.Contains(line, "Adult") {
			found = true
			break
		}
	}
	if !found {
		t.Logf("warning: expected stdout to contain 'Adult', got: %v", exec.Logs.Stdout)
	}
}
