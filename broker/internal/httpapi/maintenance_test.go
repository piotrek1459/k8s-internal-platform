package httpapi

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func TestMaintenanceFenceWaitsForAdmittedMutations(t *testing.T) {
	dir := t.TempDir()
	r := NewRouter(Config{MaintenanceDirectory: dir, Logger: discardLogger()})
	entered, release, done := make(chan struct{}), make(chan struct{}), make(chan struct{})
	h := r.maintenanceBoundary(http.HandlerFunc(func(w http.ResponseWriter, req *http.Request) {
		if req.Method == http.MethodPost {
			close(entered)
			<-release
		}
		w.WriteHeader(200)
	}))
	go func() {
		h.ServeHTTP(httptest.NewRecorder(), httptest.NewRequest("POST", "/api/v1/apps", nil))
		close(done)
	}()
	<-entered
	id := strings.Repeat("a", 32)
	raw, _ := json.Marshal(id)
	if err := os.WriteFile(filepath.Join(dir, "request"), raw, 0644); err != nil {
		t.Fatal(err)
	}
	rec := httptest.NewRecorder()
	h.ServeHTTP(rec, httptest.NewRequest("POST", "/api/v1/apps", nil))
	if rec.Code != 503 {
		t.Fatalf("new mutation: %d", rec.Code)
	}
	ready := make(chan struct{})
	go func() { h.ServeHTTP(httptest.NewRecorder(), httptest.NewRequest("GET", "/readyz", nil)); close(ready) }()
	select {
	case <-ready:
		t.Fatal("acknowledged while mutation in flight")
	case <-time.After(25 * time.Millisecond):
	}
	if _, err := os.Stat(filepath.Join(dir, "ack")); !os.IsNotExist(err) {
		t.Fatal("premature ack")
	}
	close(release)
	<-done
	select {
	case <-ready:
	case <-time.After(time.Second):
		t.Fatal("missing acknowledgement")
	}
	got, err := os.ReadFile(filepath.Join(dir, "ack"))
	if err != nil || string(got) != string(raw) {
		t.Fatal("wrong acknowledgement", err)
	}
	if err := os.Remove(filepath.Join(dir, "request")); err != nil {
		t.Fatal(err)
	}
	rec = httptest.NewRecorder()
	h.ServeHTTP(rec, httptest.NewRequest("GET", "/healthz", nil))
	if rec.Code != 200 {
		t.Fatal(rec.Code)
	}
}

func TestMalformedMaintenanceRequestFailsClosedWithoutAck(t *testing.T) {
	dir := t.TempDir()
	r := NewRouter(Config{MaintenanceDirectory: dir})
	if err := os.WriteFile(filepath.Join(dir, "request"), []byte("invalid"), 0644); err != nil {
		t.Fatal(err)
	}
	h := r.maintenanceBoundary(http.HandlerFunc(func(w http.ResponseWriter, req *http.Request) { t.Fatal("admitted request") }))
	for _, method := range []string{"POST", "GET"} {
		rec := httptest.NewRecorder()
		h.ServeHTTP(rec, httptest.NewRequest(method, "/readyz", nil))
		if rec.Code != 503 {
			t.Fatal(rec.Code)
		}
	}
	if _, err := os.Stat(filepath.Join(dir, "ack")); !os.IsNotExist(err) {
		t.Fatal("invalid ack")
	}
}

func TestUpgradeReadinessRetainsMutationFence(t *testing.T) {
	for _, marker := range []struct {
		id    string
		ready int
	}{
		{"upgrade-" + strings.Repeat("a", 24), 200},
		{strings.Repeat("a", 32), 503},
		{"upgrade-" + strings.Repeat("z", 24), 503},
		{"upgrade-" + strings.Repeat("a", 23), 503},
	} {
		t.Run(marker.id, func(t *testing.T) {
			dir := t.TempDir()
			raw, _ := json.Marshal(marker.id)
			if err := os.WriteFile(filepath.Join(dir, "request"), raw, 0644); err != nil {
				t.Fatal(err)
			}
			r := NewRouter(Config{MaintenanceDirectory: dir, Logger: discardLogger()})
			for _, method := range []string{"GET", "POST", "PUT", "PATCH", "DELETE"} {
				rec := httptest.NewRecorder()
				r.Handler().ServeHTTP(rec, httptest.NewRequest(method, "/readyz", nil))
				want := 503
				if method == "GET" {
					want = marker.ready
				}
				if rec.Code != want {
					t.Fatalf("%s: %d; expected %d", method, rec.Code, want)
				}
			}
		})
	}
}
