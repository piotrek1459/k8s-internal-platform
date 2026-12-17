package httpapi

import (
	"context"
	"errors"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"k8s-internal-platform/broker/internal/auth"
	"k8s-internal-platform/broker/internal/metrics"
	"k8s-internal-platform/broker/internal/platform"
	"k8s-internal-platform/broker/internal/store"
)

func TestPrivateMetricsBoundaryAndResponseClasses(t *testing.T) {
	ctx := t.Context()
	db, err := store.Open(ctx, filepath.Join(t.TempDir(), "store.db"))
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	st := store.New(db)
	svc := auth.NewService(st, platform.RandomIDGenerator{}, platform.SystemClock{}, "boot-token", time.Minute)
	if err := svc.Setup(ctx, "boot-token", "a-strong-password"); err != nil {
		t.Fatal(err)
	}
	token, _, err := svc.Login(ctx, "a-strong-password")
	if err != nil {
		t.Fatal(err)
	}
	cfg := Config{Store: st, Auth: svc, Logger: discardLogger(), Metrics: &metrics.Registry{}, ActiveOperations: st.ActiveOperationCounts, MaintenanceDirectory: t.TempDir(), PrivateNetwork: homeConfig()}
	h := NewRouter(cfg).Handler()
	request := func(path string, session bool) *http.Request {
		req := httptest.NewRequest("GET", "http://192.168.10.5:8080"+path, nil)
		if session {
			req.AddCookie(&http.Cookie{Name: sessionCookieName, Value: token})
		}
		return req
	}
	for _, session := range []bool{false, true} {
		req := request("/metrics", session)
		if !session && do(h, req).Code != 401 {
			t.Fatal("anonymous scrape accepted")
		}
		req.Header.Set("Authorization", "Bearer private-token")
		if do(h, req).Code != 401 {
			t.Fatal("bearer or mixed authentication accepted")
		}
	}
	req := request("/metrics", true)
	req.Host = "app-other-kip-123456abcdef.local:8080"
	if do(h, req).Code != 421 {
		t.Fatal("application host accepted")
	}
	req = request("/metrics", true)
	req.Header.Set("Origin", "http://other.local")
	if do(h, req).Code != 403 {
		t.Fatal("cross-origin scrape accepted")
	}
	for _, path := range []string{"/", "/healthz", "/readyz", "/metrics"} {
		do(h, request(path, true))
	}
	if do(h, request("/api/v1/auth/me", true)).Code != 200 {
		t.Fatal("session invalid")
	}
	if do(h, request("/api/v1/apps/private-app?secret=hidden", false)).Code != 401 {
		t.Fatal("expected API refusal")
	}
	if err := os.WriteFile(filepath.Join(cfg.MaintenanceDirectory, "request"), []byte("active"), 0600); err != nil {
		t.Fatal(err)
	}
	req = request("/api/v1/apps", true)
	req.Method = "POST"
	if do(h, req).Code != 503 {
		t.Fatal("expected maintenance refusal")
	}
	rec := do(h, request("/metrics", true))
	if rec.Code != 200 || rec.Header().Get("Cache-Control") != "no-store" || rec.Header().Get("Content-Type") != "text/plain; version=0.0.4; charset=utf-8" {
		t.Fatalf("metrics response %d %v", rec.Code, rec.Header())
	}
	body := rec.Body.String()
	for _, s := range []string{token, "private-token", "private-app", "hidden", "/api/v1/", "a-strong-password"} {
		if strings.Contains(body, s) {
			t.Fatal("sensitive value in metrics")
		}
	}
	for _, class := range []string{"2xx", "4xx", "5xx"} {
		if !strings.Contains(body, `kip_api_request_duration_seconds_count{class="`+class+"\"} 1\n") {
			t.Errorf("wrong count for %s", class)
		}
	}
	if do(h, request("/metrics", true)).Body.String() != body {
		t.Fatal("scrape inflated metrics")
	}

	cfg.ActiveOperations = func(ctx context.Context) (map[platform.OperationState]int64, error) {
		if _, ok := ctx.Deadline(); !ok {
			t.Error("unbounded gauge query")
		}
		return nil, errors.New("sensitive database failure")
	}
	rec = do(NewRouter(cfg).Handler(), request("/metrics", true))
	if rec.Code != 503 || strings.Contains(rec.Body.String(), "sensitive") || strings.Contains(rec.Body.String(), "kip_") {
		t.Fatal("expected a redacted error without partial metrics")
	}
	cfg.Auth = nil
	if do(NewRouter(cfg).Handler(), request("/metrics", false)).Code != 404 {
		t.Fatal("missing auth must disable the endpoint")
	}
}

func TestAPIImplicitStatus(t *testing.T) {
	r := NewRouter(Config{Metrics: &metrics.Registry{}})
	for _, body := range []string{"", "hello"} {
		handler := r.measureAPI(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
			if body != "" {
				_, _ = w.Write([]byte(body))
			}
		}))
		do(handler, httptest.NewRequest("GET", "/api/v1/demo", nil))
	}
	var output strings.Builder
	r.cfg.Metrics.WritePrometheus(&output, nil)
	if !strings.Contains(output.String(), `kip_api_request_duration_seconds_count{class="2xx"} 2`) {
		t.Fatal("implicit success missing")
	}
}
