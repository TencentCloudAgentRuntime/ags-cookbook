package test_test

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"testing"
	"time"

	"github.com/go-rod/rod"
	"github.com/gorilla/websocket"
)

const (
	nginxBase = "http://localhost:9000"
	cdpBase   = "http://localhost:9000/cdp"
	envdPort  = 49983
)

// ---------- Health checks / 健康检查 ----------

func checkHTTP(t *testing.T, url, name string, timeout time.Duration) {
	t.Helper()
	deadline := time.Now().Add(timeout)
	var lastErr error
	for time.Now().Before(deadline) {
		ctx, cancel := context.WithTimeout(context.Background(), 2*time.Second)
		req, _ := http.NewRequestWithContext(ctx, http.MethodGet, url, nil)
		resp, err := http.DefaultClient.Do(req)
		cancel()
		if err == nil {
			resp.Body.Close()
			if resp.StatusCode >= 200 && resp.StatusCode < 400 {
				return
			}
			lastErr = fmt.Errorf("status %d", resp.StatusCode)
		} else {
			lastErr = err
		}
		time.Sleep(time.Second)
	}
	t.Fatalf("%s (%s) not ready after %v: %v", name, url, timeout, lastErr)
}

func healthCheckAll(t *testing.T) {
	t.Helper()
	checkHTTP(t, nginxBase+"/ping", "nginx/ping", 30*time.Second)
	checkHTTP(t, nginxBase+"/health", "aio health", 30*time.Second)
	checkHTTP(t, cdpBase+"/json/version", "chromium CDP via nginx", 30*time.Second)
	checkHTTP(t, nginxBase+"/novnc/", "noVNC via nginx", 30*time.Second)
	checkHTTP(t, fmt.Sprintf("http://localhost:%d/health", envdPort), "envd", 30*time.Second)
}

// getCDPWebSocketURL gets the CDP browser WebSocket URL through nginx. / 通过 nginx 代理获取 CDP browser WebSocket URL。
func getCDPWebSocketURL(t *testing.T) string {
	t.Helper()
	resp, err := (&http.Client{Timeout: 5 * time.Second}).Get(cdpBase + "/json/version")
	if err != nil {
		t.Fatalf("GET /cdp/json/version: %v", err)
	}
	defer resp.Body.Close()
	body, _ := io.ReadAll(resp.Body)

	var info map[string]interface{}
	if err := json.Unmarshal(body, &info); err != nil {
		t.Fatalf("parse version JSON: %v", err)
	}
	wsURL, _ := info["webSocketDebuggerUrl"].(string)
	if wsURL == "" {
		t.Fatal("no webSocketDebuggerUrl in /json/version")
	}
	return wsURL
}

// ---------- Nginx / basic connectivity / 基础联通性 ----------

func TestNginx_Ping(t *testing.T) {
	healthCheckAll(t)

	resp, err := http.Get(nginxBase + "/ping")
	if err != nil {
		t.Fatalf("GET /ping: %v", err)
	}
	defer resp.Body.Close()

	if resp.StatusCode != 200 {
		t.Fatalf("expected 200, got %d", resp.StatusCode)
	}

	body, _ := io.ReadAll(resp.Body)
	var result map[string]string
	if err := json.Unmarshal(body, &result); err != nil {
		t.Fatalf("parse body: %v", err)
	}
	if result["status"] != "ok" {
		t.Fatalf("unexpected status: %v", result)
	}
	t.Logf("ping response: %s", body)
}

func TestNginx_CORS_Headers(t *testing.T) {
	healthCheckAll(t)

	req, _ := http.NewRequest(http.MethodOptions, nginxBase+"/ping", nil)
	req.Header.Set("Origin", "http://example.com")
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatalf("OPTIONS /ping: %v", err)
	}
	defer resp.Body.Close()

	if resp.StatusCode != 204 {
		t.Fatalf("expected 204 for OPTIONS, got %d", resp.StatusCode)
	}
	if resp.Header.Get("Access-Control-Allow-Origin") == "" {
		t.Fatal("missing Access-Control-Allow-Origin header")
	}
	t.Logf("CORS headers OK: %v", resp.Header.Get("Access-Control-Allow-Origin"))
}

// ---------- Chromium CDP through nginx /cdp/ proxy / 通过 nginx /cdp/ 代理 ----------

func TestChromium_CDP_Version(t *testing.T) {
	healthCheckAll(t)

	resp, err := (&http.Client{Timeout: 5 * time.Second}).Get(cdpBase + "/json/version")
	if err != nil {
		t.Fatalf("GET /cdp/json/version: %v", err)
	}
	defer resp.Body.Close()

	if resp.StatusCode != 200 {
		t.Fatalf("expected 200, got %d", resp.StatusCode)
	}

	body, _ := io.ReadAll(resp.Body)
	var info map[string]interface{}
	if err := json.Unmarshal(body, &info); err != nil {
		t.Fatalf("parse version JSON: %v", err)
	}
	if info["Browser"] == nil {
		t.Fatalf("missing Browser field in CDP version: %s", body)
	}
	t.Logf("CDP version: %s", info["Browser"])
}

func TestChromium_CDP_List(t *testing.T) {
	healthCheckAll(t)

	resp, err := http.Get(cdpBase + "/json/list")
	if err != nil {
		t.Fatalf("GET /cdp/json/list: %v", err)
	}
	defer resp.Body.Close()

	if resp.StatusCode != 200 {
		t.Fatalf("expected 200, got %d", resp.StatusCode)
	}

	body, _ := io.ReadAll(resp.Body)
	var targets []map[string]interface{}
	if err := json.Unmarshal(body, &targets); err != nil {
		t.Fatalf("parse target list JSON: %v", err)
	}
	t.Logf("CDP targets: %d", len(targets))
}

// ---------- Rod CDP automation through nginx / 通过 nginx 代理的 Rod CDP 自动化 ----------

func connectBrowser(t *testing.T) *rod.Browser {
	t.Helper()
	ctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
	t.Cleanup(cancel)
	return rod.New().Context(ctx).ControlURL(getCDPWebSocketURL(t)).WithPanic(func(v interface{}) {
		t.Fatalf("Rod operation failed: %v", v)
	}).MustConnect()
}

func TestRod_Navigate(t *testing.T) {
	healthCheckAll(t)

	browser := connectBrowser(t)

	page := browser.MustPage("about:blank")
	defer page.MustClose()

	page.MustNavigate("data:text/html,<title>Sandbox navigation</title>").MustWaitLoad()
	title := page.MustEval("() => document.title").String()
	if title != "Sandbox navigation" {
		t.Fatalf("unexpected page title: %q", title)
	}
}

func TestRod_EvaluateJS(t *testing.T) {
	healthCheckAll(t)

	browser := connectBrowser(t)

	page := browser.MustPage("about:blank")
	defer page.MustClose()

	result := page.MustEval("() => 1 + 1").Int()
	if result != 2 {
		t.Fatalf("expected 2, got %d", result)
	}
	t.Logf("JS eval 1+1 = %d", result)
}

func TestRod_PageContent(t *testing.T) {
	healthCheckAll(t)

	browser := connectBrowser(t)

	page := browser.MustPage("data:text/html,<h1>Hello</h1>")
	defer page.MustClose()
	page.MustWaitStable()

	content := page.MustElement("h1").MustText()
	if content != "Hello" {
		t.Fatalf("expected 'Hello', got %q", content)
	}
	t.Logf("h1 content: %s", content)
}

func TestRod_Screenshot(t *testing.T) {
	healthCheckAll(t)

	browser := connectBrowser(t)

	page := browser.MustPage("about:blank")
	defer page.MustClose()

	buf, err := page.Screenshot(true, nil)
	if err != nil {
		t.Fatalf("screenshot: %v", err)
	}
	if len(buf) == 0 {
		t.Fatal("screenshot is empty")
	}
	if len(buf) < 4 || buf[0] != 0x89 || buf[1] != 0x50 {
		t.Fatalf("not a valid PNG")
	}
	t.Logf("screenshot: %d bytes", len(buf))
}

// ---------- NoVNC / NoVNC ----------

func TestNoVNC_HTTPReachableViaNginx(t *testing.T) {
	healthCheckAll(t)

	resp, err := http.Get(nginxBase + "/novnc/")
	if err != nil {
		t.Fatalf("GET /novnc/ via nginx: %v", err)
	}
	defer resp.Body.Close()

	if resp.StatusCode != 200 {
		t.Fatalf("expected 200, got %d", resp.StatusCode)
	}
	body, _ := io.ReadAll(resp.Body)
	if len(body) == 0 {
		t.Fatal("noVNC returned empty body")
	}
	t.Logf("noVNC via nginx: %d bytes", len(body))
}

func TestNoVNC_WebSocket_Upgrade(t *testing.T) {
	healthCheckAll(t)

	dialer := websocket.Dialer{HandshakeTimeout: 5 * time.Second, Subprotocols: []string{"binary"}}
	conn, resp, err := dialer.Dial("ws://localhost:9000/websockify", http.Header{
		"Origin": []string{nginxBase},
	})
	if err != nil {
		t.Fatalf("noVNC WebSocket upgrade: %v", err)
	}
	defer conn.Close()
	if resp.StatusCode != http.StatusSwitchingProtocols {
		t.Fatalf("unexpected status: %s", resp.Status)
	}
	// x11vnc may still be processing TCP probes from the AIO health checks.
	if err := conn.SetReadDeadline(time.Now().Add(15 * time.Second)); err != nil {
		t.Fatal(err)
	}
	_, banner, err := conn.ReadMessage()
	if err != nil || !bytes.HasPrefix(banner, []byte("RFB ")) {
		t.Fatalf("invalid VNC greeting %q: %v", banner, err)
	}
}

// ---------- Envd service / Envd 服务 ----------

func TestEnvd_Health(t *testing.T) {
	healthCheckAll(t)

	resp, err := http.Get(fmt.Sprintf("http://localhost:%d/health", envdPort))
	if err != nil {
		t.Fatalf("GET /health: %v", err)
	}
	defer resp.Body.Close()

	if resp.StatusCode < 200 || resp.StatusCode >= 300 {
		t.Fatalf("expected 2xx, got %d", resp.StatusCode)
	}
	t.Logf("envd health: %d", resp.StatusCode)
}
