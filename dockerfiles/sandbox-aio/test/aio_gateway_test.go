package test_test

import (
	"bytes"
	"io"
	"net/http"
	"testing"
	"time"

	"github.com/gorilla/websocket"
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

func TestAIO_VSCodeProxy(t *testing.T) {
	healthCheckAll(t)
	resp, err := (&http.Client{Timeout: 10 * time.Second}).Get(nginxBase + "/vscode/")
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	body, err := io.ReadAll(resp.Body)
	if err != nil {
		t.Fatal(err)
	}
	if resp.StatusCode != http.StatusOK || !bytes.Contains(body, []byte("vscode-workbench-web-configuration")) {
		t.Fatalf("expected VS Code workbench, got %s (%d bytes)", resp.Status, len(body))
	}
}

func TestAIO_TTYDWebSocket(t *testing.T) {
	healthCheckAll(t)
	dialer := websocket.Dialer{HandshakeTimeout: 5 * time.Second, Subprotocols: []string{"tty"}}
	conn, resp, err := dialer.Dial("ws://localhost:9000/ttyd/ws", http.Header{"Origin": []string{nginxBase}})
	if err != nil {
		t.Fatal(err)
	}
	defer conn.Close()
	if resp.StatusCode != http.StatusSwitchingProtocols || conn.Subprotocol() != "tty" {
		t.Fatalf("unexpected ttyd handshake: %s, protocol %q", resp.Status, conn.Subprotocol())
	}
}
