package test_test

import (
	"context"
	"fmt"
	"net/http"
	"testing"
	"time"

	"github.com/TencentCloudAgentRuntime/ags-go-sdk/connection"
	toolcode "github.com/TencentCloudAgentRuntime/ags-go-sdk/tool/code"
	toolcommand "github.com/TencentCloudAgentRuntime/ags-go-sdk/tool/command"
	toolfs "github.com/TencentCloudAgentRuntime/ags-go-sdk/tool/filesystem"
)

// Sandbox 提供本地运行所需的三个客户端，连接到本地服务。
// 参考 main.go：filesystem/command 走 localhost:49983，code 走 localhost:49999。
type Sandbox struct {
	Code     *toolcode.Client
	Commands *toolcommand.Client
	Files    *toolfs.Client
}

// newSandbox 创建本地沙箱客户端集合，供各测试使用。
func newSandbox(t *testing.T) *Sandbox {
	t.Helper()

	// 健康检查探针
	if err := healthCheck(t); err != nil {
		t.Fatalf("health check failed: %v", err)
	}

	files, err := toolfs.New(&connection.Config{Domain: "127.0.0.1:49983", Scheme: "http"})
	if err != nil {
		t.Fatalf("init filesystem client: %v", err)
	}
	commands, err := toolcommand.New(&connection.Config{Domain: "127.0.0.1:49983", Scheme: "http"})
	if err != nil {
		t.Fatalf("init command client: %v", err)
	}
	code := toolcode.New(&connection.Config{Domain: "127.0.0.1:49999", Scheme: "http"})
	// toolcode.New 看起来不返回 error；若后续调用失败会在测试中体现

	return &Sandbox{
		Code:     code,
		Commands: commands,
		Files:    files,
	}
}

// healthCheck 对所有服务进行健康检查，支持重试
func healthCheck(t *testing.T) error {
	t.Helper()

	services := []struct {
		url  string
		name string
	}{
		{"http://127.0.0.1:49983/health", "filesystem/command"},
		{"http://127.0.0.1:49999/health", "code"},
	}

	for _, svc := range services {
		if err := checkServiceHealthWithRetry(svc.url, svc.name, 30*time.Second, 1*time.Second); err != nil {
			return fmt.Errorf("%s service: %w", svc.name, err)
		}
	}

	return nil
}

// checkServiceHealthWithRetry 检查服务健康状态，支持重试
// timeout: 总超时时间
// retryInterval: 每次重试的间隔
func checkServiceHealthWithRetry(url, serviceName string, timeout, retryInterval time.Duration) error {
	deadline := time.Now().Add(timeout)
	var lastErr error

	for time.Now().Before(deadline) {
		ctx, cancel := context.WithTimeout(context.Background(), retryInterval)
		err := checkServiceHealth(ctx, url)
		cancel()

		if err == nil {
			return nil
		}

		lastErr = err
		time.Sleep(retryInterval)
	}

	return fmt.Errorf("%s unreachable after %v: %w", serviceName, timeout, lastErr)
}

// checkServiceHealth 执行单次健康检查
func checkServiceHealth(ctx context.Context, url string) error {
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, url, nil)
	if err != nil {
		return fmt.Errorf("create request: %w", err)
	}

	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		return fmt.Errorf("request failed: %w", err)
	}
	defer resp.Body.Close()

	// 接受所有 2xx 系列状态码（200-299）
	if resp.StatusCode < 200 || resp.StatusCode >= 300 {
		return fmt.Errorf("returned status %d", resp.StatusCode)
	}

	return nil
}
