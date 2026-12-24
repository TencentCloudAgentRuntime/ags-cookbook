package test_test

import (
	"context"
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
	requireOutput(t, exec, "Sum: 30")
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
	requireOutput(t, exec, "Total: 15")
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
	requireOutput(t, exec, "Using Java version 17")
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
	requireOutput(t, exec, "Result: 42")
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
	requireOutput(t, exec, "Total: 55")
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
	requireOutput(t, exec2, "Number: 99")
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
	requireOutput(t, exec, "Adult")
}
