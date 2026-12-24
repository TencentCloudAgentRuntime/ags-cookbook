package test_test

import (
	"context"
	"strings"
	"testing"

	toolcode "github.com/TencentCloudAgentRuntime/ags-go-sdk/tool/code"
)

// TestRunCode_R_Basic 测试 R 基本算术运算
func TestRunCode_R_Basic(t *testing.T) {
	sb := newSandbox(t)

	opts := &toolcode.RunCodeConfig{Language: "r"}
	code := "x <- 10\ny <- 20\nsumResult <- x + y\nprint(paste('Sum:', sumResult))"
	exec, err := sb.Code.RunCode(context.TODO(), code, opts, nil)
	if err != nil {
		t.Fatalf("R RunCode error: %v", err)
	}
	if exec.Error != nil {
		t.Fatalf("R execution error: %+v", exec.Error)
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

// TestRunCode_R_Vector 测试 R 向量操作
func TestRunCode_R_Vector(t *testing.T) {
	sb := newSandbox(t)

	opts := &toolcode.RunCodeConfig{Language: "r"}
	code := "numbers <- c(1, 2, 3, 4, 5)\ntotal <- sum(numbers)\nprint(paste('Total:', total))"
	exec, err := sb.Code.RunCode(context.TODO(), code, opts, nil)
	if err != nil {
		t.Fatalf("R vector test error: %v", err)
	}
	if exec.Error != nil {
		t.Fatalf("R execution error: %+v", exec.Error)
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

// TestRunCode_R_DataFrame 测试 R 数据框操作
func TestRunCode_R_DataFrame(t *testing.T) {
	sb := newSandbox(t)

	opts := &toolcode.RunCodeConfig{Language: "r"}
	code := `df <- data.frame(
    name = c('Alice', 'Bob'),
    age = c(25, 30)
)
print(paste('Rows:', nrow(df)))`
	exec, err := sb.Code.RunCode(context.TODO(), code, opts, nil)
	if err != nil {
		t.Fatalf("R dataframe test error: %v", err)
	}
	if exec.Error != nil {
		t.Fatalf("R execution error: %+v", exec.Error)
	}
	found := false
	for _, line := range exec.Logs.Stdout {
		if strings.Contains(line, "Rows") && strings.Contains(line, "2") {
			found = true
			break
		}
	}
	if !found {
		t.Logf("warning: expected stdout to contain 'Rows: 2', got: %v", exec.Logs.Stdout)
	}
}

// TestRunCode_R_Function 测试 R 函数定义和调用
func TestRunCode_R_Function(t *testing.T) {
	sb := newSandbox(t)

	opts := &toolcode.RunCodeConfig{Language: "r"}
	code := `calculate_mean <- function(values) {
    return(mean(values))
}
data <- c(10, 20, 30, 40, 50)
meanResult <- calculate_mean(data)
print(paste('Mean:', meanResult))`
	exec, err := sb.Code.RunCode(context.TODO(), code, opts, nil)
	if err != nil {
		t.Fatalf("R function test error: %v", err)
	}
	if exec.Error != nil {
		t.Fatalf("R execution error: %+v", exec.Error)
	}
	found := false
	for _, line := range exec.Logs.Stdout {
		if strings.Contains(line, "Mean") && strings.Contains(line, "30") {
			found = true
			break
		}
	}
	if !found {
		t.Logf("warning: expected stdout to contain 'Mean: 30', got: %v", exec.Logs.Stdout)
	}
}

// TestRunCode_R_Plot 测试 R 基本统计
func TestRunCode_R_Statistics(t *testing.T) {
	sb := newSandbox(t)

	opts := &toolcode.RunCodeConfig{Language: "r"}
	code := `data <- c(1, 2, 3, 4, 5, 6, 7, 8, 9, 10)
median_val <- median(data)
print(paste('Median:', median_val))`
	exec, err := sb.Code.RunCode(context.TODO(), code, opts, nil)
	if err != nil {
		t.Fatalf("R statistics test error: %v", err)
	}
	if exec.Error != nil {
		t.Fatalf("R execution error: %+v", exec.Error)
	}
	found := false
	for _, line := range exec.Logs.Stdout {
		if strings.Contains(line, "Median") && strings.Contains(line, "5.5") {
			found = true
			break
		}
	}
	if !found {
		t.Logf("warning: expected stdout to contain 'Median: 5.5', got: %v", exec.Logs.Stdout)
	}
}

// TestRunCode_R_Context 测试 R 在上下文中执行
func TestRunCode_R_Context(t *testing.T) {
	sb := newSandbox(t)

	// 创建 R 上下文
	ctxObj, err := sb.Code.CreateCodeContext(context.TODO(), &toolcode.CreateCodeContextConfig{
		Language: "r",
	})
	if err != nil {
		t.Fatalf("CreateCodeContext error: %v", err)
	}
	if ctxObj.Id == "" {
		t.Fatalf("invalid context: %+v", ctxObj)
	}

	// 第一次执行：定义变量
	opts := &toolcode.RunCodeConfig{ContextId: ctxObj.Id}
	exec1, err := sb.Code.RunCode(context.TODO(), "my_var <- 42", opts, nil)
	if err != nil {
		t.Fatalf("First execution error: %v", err)
	}
	if exec1.Error != nil {
		t.Fatalf("First execution runtime error: %+v", exec1.Error)
	}

	// 第二次执行：使用之前定义的变量
	exec2, err := sb.Code.RunCode(context.TODO(), "print(paste('Value:', my_var))", opts, nil)
	if err != nil {
		t.Fatalf("Second execution error: %v", err)
	}
	if exec2.Error != nil {
		t.Fatalf("Second execution runtime error: %+v", exec2.Error)
	}

	found := false
	for _, line := range exec2.Logs.Stdout {
		if strings.Contains(line, "Value") && strings.Contains(line, "42") {
			found = true
			break
		}
	}
	if !found {
		t.Logf("warning: expected stdout to contain 'Value: 42', got: %v", exec2.Logs.Stdout)
	}
}

// TestRunCode_R_Sequence 测试 R 序列操作
func TestRunCode_R_Sequence(t *testing.T) {
	sb := newSandbox(t)

	opts := &toolcode.RunCodeConfig{Language: "r"}
	code := "sequence <- seq(1, 10, by=2)\nprint(paste('Length:', length(sequence)))"
	exec, err := sb.Code.RunCode(context.TODO(), code, opts, nil)
	if err != nil {
		t.Fatalf("R sequence test error: %v", err)
	}
	if exec.Error != nil {
		t.Fatalf("R execution error: %+v", exec.Error)
	}
	found := false
	for _, line := range exec.Logs.Stdout {
		if strings.Contains(line, "Length") && strings.Contains(line, "5") {
			found = true
			break
		}
	}
	if !found {
		t.Logf("warning: expected stdout to contain 'Length: 5', got: %v", exec.Logs.Stdout)
	}
}
