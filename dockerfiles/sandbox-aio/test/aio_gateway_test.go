package test_test

import (
	"io"
	"net/http"
	"testing"
)

func TestAIO_GatewayHealth(t *testing.T) {
	healthCheckAll(t)

	resp, err := http.Get(nginxBase + "/health")
	if err != nil {
		t.Fatalf("GET /health: %v", err)
	}
	defer resp.Body.Close()

	if resp.StatusCode != http.StatusOK {
		t.Fatalf("expected 200, got %d", resp.StatusCode)
	}
}

func TestAIO_Home(t *testing.T) {
	healthCheckAll(t)

	resp, err := http.Get(nginxBase + "/")
	if err != nil {
		t.Fatalf("GET /: %v", err)
	}
	defer resp.Body.Close()

	if resp.StatusCode != http.StatusOK {
		t.Fatalf("expected 200, got %d", resp.StatusCode)
	}
	body, _ := io.ReadAll(resp.Body)
	if len(body) == 0 {
		t.Fatal("home page returned empty body")
	}
}

func TestAIO_VSCodeBootPage(t *testing.T) {
	healthCheckAll(t)

	resp, err := http.Get(nginxBase + "/vscode-sw-boot.html")
	if err != nil {
		t.Fatalf("GET /vscode-sw-boot.html: %v", err)
	}
	defer resp.Body.Close()

	if resp.StatusCode != http.StatusOK {
		t.Fatalf("expected 200, got %d", resp.StatusCode)
	}
	body, _ := io.ReadAll(resp.Body)
	if len(body) == 0 {
		t.Fatal("VS Code boot page returned empty body")
	}
}

func TestAIO_TTYDReachable(t *testing.T) {
	healthCheckAll(t)

	resp, err := http.Get(nginxBase + "/ttyd/")
	if err != nil {
		t.Fatalf("GET /ttyd/: %v", err)
	}
	defer resp.Body.Close()

	if resp.StatusCode != http.StatusOK {
		t.Fatalf("expected 200, got %d", resp.StatusCode)
	}
	body, _ := io.ReadAll(resp.Body)
	if len(body) == 0 {
		t.Fatal("ttyd returned empty body")
	}
}
