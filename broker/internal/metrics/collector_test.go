package metrics

import (
	"context"
	"crypto/sha256"
	"errors"
	"fmt"
	"net/http"
	"net/http/httptest"
	"runtime"
	"strings"
	"testing"
	"time"

	"k8s-internal-platform/broker/internal/platform"
)

type testSource struct {
	digest      string
	unavailable bool
}

func (s testSource) ScrapeDigest(context.Context) (string, error) {
	if s.unavailable {
		return s.digest, errors.New("private failure")
	}
	return s.digest, nil
}
func (s testSource) WorkloadTotals(context.Context) (Workloads, error) {
	return Workloads{Desired: 3, Ready: 2, Restarts: 1}, nil
}

func TestCollectorScope(t *testing.T) {
	token := "kip_ob_" + strings.Repeat("a", 64)
	digest := fmt.Sprintf("%x", sha256.Sum256([]byte(token)))
	sample := false
	c := Collector{Source: testSource{digest: digest}, Registry: &Registry{}, DataDirectory: t.TempDir(),
		Counts: func(context.Context) (map[platform.OperationState]int64, error) { sample = true; return nil, nil }}
	for _, tc := range []struct {
		name   string
		mutate func(*http.Request)
		want   int
	}{
		{"wrong host", func(r *http.Request) { r.Host = "admin.example" }, 404},
		{"wrong method", func(r *http.Request) { r.Method = "POST" }, 404},
		{"query", func(r *http.Request) { r.URL.RawQuery = "a=1" }, 404},
		{"escaped path", func(r *http.Request) { r.URL.RawPath = "/internal/%6Detrics" }, 404},
		{"missing", func(r *http.Request) { r.Header.Del("Authorization") }, 401},
		{"machine", func(r *http.Request) { r.Header.Set("Authorization", "Bearer kip_mt_"+strings.Repeat("a", 64)) }, 401},
		{"mismatch", func(r *http.Request) { r.Header.Set("Authorization", "Bearer kip_ob_"+strings.Repeat("b", 64)) }, 401},
		{"duplicate", func(r *http.Request) { r.Header.Add("Authorization", "Bearer "+token) }, 401},
		{"mixed", func(r *http.Request) { r.Header.Set("Cookie", "session=canary") }, 401},
		{"forwarded", func(r *http.Request) { r.Header.Set("X-Forwarded-Host", "admin.example") }, 401},
		{"origin", func(r *http.Request) { r.Header.Set("Origin", "https://admin.example") }, 401},
	} {
		t.Run(tc.name, func(t *testing.T) {
			r := httptest.NewRequest(http.MethodGet, "http://platform.platform-system.svc"+CollectorPath, nil)
			r.Header.Set("Authorization", "Bearer "+token)
			tc.mutate(r)
			w := httptest.NewRecorder()
			c.ServeHTTP(w, r)
			if sample || w.Code != tc.want || strings.Contains(w.Body.String(), token) || w.Header().Get("Cache-Control") != "no-store" {
				t.Fatalf("status %d, sampled %v", w.Code, sample)
			}
		})
	}
	r := httptest.NewRequest(http.MethodGet, "http://platform.platform-system.svc:80"+CollectorPath, nil)
	r.Header.Set("Authorization", "Bearer "+token)
	c.Source = testSource{digest: digest, unavailable: true}
	w := httptest.NewRecorder()
	c.ServeHTTP(w, r)
	if w.Code != 401 || sample || w.Body.Len() != 0 {
		t.Fatal("unavailable digest must fail closed")
	}
	c.Source = testSource{digest: digest}
	w = httptest.NewRecorder()
	c.ServeHTTP(w, r)
	if !sample {
		t.Fatal("valid token was not recognized")
	}
	if runtime.GOOS == "linux" && (w.Code != 200 || !strings.Contains(w.Body.String(), "kip_application_ready_replicas 2\n")) {
		t.Fatal("incomplete Linux scrape")
	}
	c.Counts = func(context.Context) (map[platform.OperationState]int64, error) {
		return nil, errors.New("private failure")
	}
	w = httptest.NewRecorder()
	c.ServeHTTP(w, r)
	if w.Code != 503 || w.Body.Len() != 0 {
		t.Fatal("failed scrape disclosed a partial result")
	}
}

func TestHostCounterSemantics(t *testing.T) {
	const mem = "MemTotal: 20 kB\nMemAvailable: 4 kB\n"
	const cpu = "cpu 10 5 5 60 10 2 3 5 10 5\ncpu0 0 0 0 0 0 0 0 0\n"
	values, err := parseHost(mem, cpu)
	if err != nil || values["kip_host_memory_available_bytes"] != 4096 || values["kip_host_cpu_ticks_total"] != 100 || values["kip_host_cpu_busy_ticks_total"] != 30 {
		t.Fatal(values, err)
	}
	for _, bad := range [][2]string{{"", cpu}, {mem, "cpu 1 2"}, {mem, "cpu a 2 3 4 5 6 7 8"}, {"MemTotal: 1 kB\n", cpu}} {
		if _, err := parseHost(bad[0], bad[1]); err == nil {
			t.Fatal("accepted a partial host snapshot")
		}
	}
}

func TestOperationLogsBoundedAndAllowlisted(t *testing.T) {
	l := &operationLogs{queue: make(chan string, 1)}
	r := Registry{logs: l}
	observe := func() { r.ObserveOperation(platform.OperationUpdate, platform.OperationSucceeded, time.Second) }
	observe()
	if len(l.queue) != 0 {
		t.Fatal("logging active in lightweight mode")
	}
	l.activate()
	r.ObserveOperation("credential-canary", platform.OperationSucceeded, 0)
	r.ObserveOperation(platform.OperationUpdate, "private-user-text", 0)
	if len(l.queue) != 0 {
		t.Fatal("arbitrary text was queued")
	}
	observe()
	done := make(chan struct{})
	go func() { observe(); close(done) }()
	select {
	case <-done:
	case <-time.After(time.Second):
		t.Fatal("full log queue blocked operation observer")
	}
	if line := <-l.queue; line != "operation action=update outcome=succeeded" {
		t.Fatal("unexpected log shape")
	}
	l.until.Store(time.Now().Add(-time.Second).UnixNano())
	observe()
	if len(l.queue) != 0 {
		t.Fatal("logging continued past the authorized scrape window")
	}
}
