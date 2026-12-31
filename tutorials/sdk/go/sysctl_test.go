package example_test

import (
	"context"
	"encoding/json"
	"net/http"
	"os"
	"testing"
	"time"

	"github.com/TencentCloudAgentRuntime/ags-go-sdk/sandbox/core"
	ags "github.com/tencentcloud/tencentcloud-sdk-go/tencentcloud/ags/v20250920"
	"github.com/tencentcloud/tencentcloud-sdk-go/tencentcloud/common"
	"github.com/tencentcloud/tencentcloud-sdk-go/tencentcloud/common/profile"
)

// TestKernelSettings runs only with a dedicated non-root probe tool.
func TestKernelSettings(t *testing.T) {
	toolID := os.Getenv("AGS_SYSCTL_TOOL_ID")
	if toolID == "" {
		t.Skip("Set AGS_SYSCTL_TOOL_ID to the probe tool ID")
	}
	cred := common.NewTokenCredential(os.Getenv("TENCENTCLOUD_SECRET_ID"), os.Getenv("TENCENTCLOUD_SECRET_KEY"), os.Getenv("TENCENTCLOUD_SESSION_TOKEN"))
	client, err := ags.NewClient(cred, "ap-shanghai", profile.NewClientProfile())
	if err != nil {
		t.Fatal(err)
	}
	ctx := context.Background()
	// Use the Cloud API for creation so metadata reaches the guest at boot.
	req := ags.NewStartSandboxInstanceRequest()
	req.ToolId = &toolID
	req.Timeout = common.StringPtr("5m")
	req.Metadata = []*ags.MetadataVar{
		{Name: common.StringPtr("x-ags-vm-max-map-count"), Value: common.StringPtr("1048576")},
		{Name: common.StringPtr("x-ags-fs-inotify-max-user-watches"), Value: common.StringPtr("1048577")},
	}
	started, err := client.StartSandboxInstanceWithContext(ctx, req)
	if err != nil {
		t.Fatal(err)
	}
	if started.Response == nil || started.Response.Instance == nil || started.Response.Instance.InstanceId == nil {
		t.Fatal("Missing sandbox instance ID")
	}
	id := started.Response.Instance.InstanceId
	// Stop the instance even if Connect fails.
	defer func() {
		stop := ags.NewStopSandboxInstanceRequest()
		stop.InstanceId = id
		if _, err := client.StopSandboxInstanceWithContext(ctx, stop); err != nil {
			t.Errorf("Stop sandbox: %v", err)
		}
	}()
	sb, err := core.Connect(ctx, *id, core.WithClient(client))
	if err != nil {
		t.Fatal(err)
	}
	request, err := http.NewRequestWithContext(ctx, http.MethodGet, "https://"+sb.GetHost(8080)+"/", nil)
	if err != nil {
		t.Fatal(err)
	}
	request.Header.Set("X-Access-Token", sb.ConnectionConfig.AccessToken)
	httpClient := &http.Client{Timeout: 15 * time.Second, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
	response, err := httpClient.Do(request)
	if err != nil {
		t.Fatal(err)
	}
	defer response.Body.Close()
	if response.StatusCode != http.StatusOK {
		t.Fatal(response.Status)
	}
	var data struct {
		PID     int    `json:"pid"`
		UID     int    `json:"uid"`
		EUID    int    `json:"euid"`
		Maps    string `json:"vm.max_map_count"`
		Watches string `json:"fs.inotify.max_user_watches"`
	}
	if err := json.NewDecoder(response.Body).Decode(&data); err != nil {
		t.Fatal(err)
	}
	t.Logf("Startup values: %+v", data)
	if data.PID != 1 || data.UID == 0 || data.EUID == 0 || data.Maps != "1048576" || data.Watches != "1048577" {
		t.Fatal("Unexpected probe identity or kernel limits")
	}
}
