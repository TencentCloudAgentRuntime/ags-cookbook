package test_test

import (
	"context"
	"strings"
	"testing"

	toolcode "github.com/TencentCloudAgentRuntime/ags-go-sdk/tool/code"
)

// TestRunCode_Bash_Basic 测试 Bash 基本命令
func TestRunCode_Bash_Basic(t *testing.T) {
	sb := newSandbox(t)

	opts := &toolcode.RunCodeConfig{Language: "bash"}
	code := "echo 'Hello from Bash'\nx=10\ny=20\nsumResult=$((x + y))\necho \"Sum: $sumResult\""
	exec, err := sb.Code.RunCode(context.TODO(), code, opts, nil)
	if err != nil {
		t.Fatalf("Bash RunCode error: %v", err)
	}
	if exec.Error != nil {
		t.Fatalf("Bash execution error: %+v", exec.Error)
	}
	foundHello := false
	foundSum := false
	for _, line := range exec.Logs.Stdout {
		if strings.Contains(line, "Hello from Bash") {
			foundHello = true
		}
		if strings.Contains(line, "Sum: 30") {
			foundSum = true
		}
	}
	if !foundHello || !foundSum {
		t.Fatalf("expected stdout to contain 'Hello from Bash' and 'Sum: 30', got: %v", exec.Logs.Stdout)
	}
}

// TestRunCode_Bash_Variables 测试 Bash 变量操作
func TestRunCode_Bash_Variables(t *testing.T) {
	sb := newSandbox(t)

	opts := &toolcode.RunCodeConfig{Language: "bash"}
	code := `NAME="Bash Script"
VERSION=5
echo "Using $NAME version $VERSION"`
	exec, err := sb.Code.RunCode(context.TODO(), code, opts, nil)
	if err != nil {
		t.Fatalf("Bash variables test error: %v", err)
	}
	if exec.Error != nil {
		t.Fatalf("Bash execution error: %+v", exec.Error)
	}
	found := false
	for _, line := range exec.Logs.Stdout {
		if strings.Contains(line, "Using Bash Script version 5") {
			found = true
			break
		}
	}
	if !found {
		t.Fatalf("expected stdout to contain version info, got: %v", exec.Logs.Stdout)
	}
}

// TestRunCode_Bash_Arithmetic 测试 Bash 算术运算
func TestRunCode_Bash_Arithmetic(t *testing.T) {
	sb := newSandbox(t)

	opts := &toolcode.RunCodeConfig{Language: "bash"}
	code := `a=15
b=5
sum=$((a + b))
diff=$((a - b))
prod=$((a * b))
echo "Sum: $sum, Diff: $diff, Product: $prod"`
	exec, err := sb.Code.RunCode(context.TODO(), code, opts, nil)
	if err != nil {
		t.Fatalf("Bash arithmetic test error: %v", err)
	}
	if exec.Error != nil {
		t.Fatalf("Bash execution error: %+v", exec.Error)
	}
	found := false
	for _, line := range exec.Logs.Stdout {
		if strings.Contains(line, "Sum: 20") &&
		   strings.Contains(line, "Diff: 10") &&
		   strings.Contains(line, "Product: 75") {
			found = true
			break
		}
	}
	if !found {
		t.Fatalf("expected stdout to contain arithmetic results, got: %v", exec.Logs.Stdout)
	}
}

// TestRunCode_Bash_Conditional 测试 Bash 条件语句
func TestRunCode_Bash_Conditional(t *testing.T) {
	sb := newSandbox(t)

	opts := &toolcode.RunCodeConfig{Language: "bash"}
	code := `num=10
if [ $num -gt 5 ]; then
    echo "Number is greater than 5"
else
    echo "Number is not greater than 5"
fi`
	exec, err := sb.Code.RunCode(context.TODO(), code, opts, nil)
	if err != nil {
		t.Fatalf("Bash conditional test error: %v", err)
	}
	if exec.Error != nil {
		t.Fatalf("Bash execution error: %+v", exec.Error)
	}
	found := false
	for _, line := range exec.Logs.Stdout {
		if strings.Contains(line, "Number is greater than 5") {
			found = true
			break
		}
	}
	if !found {
		t.Fatalf("expected stdout to contain conditional result, got: %v", exec.Logs.Stdout)
	}
}

// TestRunCode_Bash_Loop 测试 Bash 循环
func TestRunCode_Bash_Loop(t *testing.T) {
	sb := newSandbox(t)

	opts := &toolcode.RunCodeConfig{Language: "bash"}
	code := `total=0
for i in 1 2 3 4 5; do
    total=$((total + i))
done
echo "Total: $total"`
	exec, err := sb.Code.RunCode(context.TODO(), code, opts, nil)
	if err != nil {
		t.Fatalf("Bash loop test error: %v", err)
	}
	if exec.Error != nil {
		t.Fatalf("Bash execution error: %+v", exec.Error)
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

// TestRunCode_Bash_Context 测试 Bash 在上下文中执行
func TestRunCode_Bash_Context(t *testing.T) {
	sb := newSandbox(t)

	// 创建 Bash 上下文
	ctxObj, err := sb.Code.CreateCodeContext(context.TODO(), &toolcode.CreateCodeContextConfig{
		Language: "bash",
	})
	if err != nil {
		t.Fatalf("CreateCodeContext error: %v", err)
	}
	if ctxObj.Id == "" {
		t.Fatalf("invalid context: %+v", ctxObj)
	}

	// 第一次执行：定义变量
	opts := &toolcode.RunCodeConfig{ContextId: ctxObj.Id}
	exec1, err := sb.Code.RunCode(context.TODO(), "MY_VAR=123", opts, nil)
	if err != nil {
		t.Fatalf("First execution error: %v", err)
	}
	if exec1.Error != nil {
		t.Fatalf("First execution runtime error: %+v", exec1.Error)
	}

	// 第二次执行：使用之前定义的变量
	exec2, err := sb.Code.RunCode(context.TODO(), "echo \"Variable: $MY_VAR\"", opts, nil)
	if err != nil {
		t.Fatalf("Second execution error: %v", err)
	}
	if exec2.Error != nil {
		t.Fatalf("Second execution runtime error: %+v", exec2.Error)
	}

	found := false
	for _, line := range exec2.Logs.Stdout {
		if strings.Contains(line, "Variable: 123") {
			found = true
			break
		}
	}
	if !found {
		t.Fatalf("expected stdout to contain 'Variable: 123', got: %v", exec2.Logs.Stdout)
	}
}

// TestRunCode_Bash_StringManipulation 测试 Bash 字符串操作
func TestRunCode_Bash_StringManipulation(t *testing.T) {
	sb := newSandbox(t)

	opts := &toolcode.RunCodeConfig{Language: "bash"}
	code := `str="Hello World"
length=${#str}
echo "Length: $length"`
	exec, err := sb.Code.RunCode(context.TODO(), code, opts, nil)
	if err != nil {
		t.Fatalf("Bash string manipulation test error: %v", err)
	}
	if exec.Error != nil {
		t.Fatalf("Bash execution error: %+v", exec.Error)
	}
	found := false
	for _, line := range exec.Logs.Stdout {
		if strings.Contains(line, "Length: 11") {
			found = true
			break
		}
	}
	if !found {
		t.Fatalf("expected stdout to contain 'Length: 11', got: %v", exec.Logs.Stdout)
	}
}
