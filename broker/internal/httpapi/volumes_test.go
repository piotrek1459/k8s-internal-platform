package httpapi

import (
	"context"

	"k8s-internal-platform/broker/internal/applications"
	"k8s-internal-platform/broker/internal/platform"
	"k8s-internal-platform/broker/internal/store"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestVolumeHTTPContractAndDisclosureBoundary(t *testing.T) {
	ctx := context.Background()
	db, err := store.Open(ctx, t.TempDir()+"/api.db")
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	st := store.New(db)
	factory := applications.Factory{IDs: platform.RandomIDGenerator{}, Clock: platform.SystemClock{}}
	req := factory.NewCreateRequest("original", platform.RevisionSpec{Replicas: 1, Storage: &platform.StorageSpec{Size: "1Gi", MountPath: "/data"}}, "key", "hash", "admin", "")
	if _, err := st.AcceptOperation(ctx, req); err != nil {
		t.Fatal(err)
	}
	h := NewRouter(Config{Store: st, Factory: factory, Volumes: st, Logger: discardLogger()}).Handler()
	v, err := st.GetVolume(ctx, req.Volume.ID)
	if err != nil {
		t.Fatal(err)
	}
	for _, path := range []string{"/api/v1/volumes", "/api/v1/volumes/" + v.ID} {
		r := do(h, httptest.NewRequest("GET", path, nil))
		if r.Code != 200 || strings.Contains(r.Body.String(), v.CreationNonce) || strings.Contains(r.Body.String(), "creationNonce") {
			t.Fatalf("unsafe volume response: %d %s", r.Code, r.Body)
		}
	}
	for _, body := range []string{`{}`, `{"version":1,"confirmation":"wrong"}`, `{"version":1,"confirmation":"` + v.ID + `","path":"/host"}`} {
		r := httptest.NewRequest("DELETE", "/api/v1/volumes/"+v.ID, strings.NewReader(body))
		r.Header.Set("X-Requested-With", "fetch")
		if rec := do(h, r); rec.Code != 400 {
			t.Fatalf("invalid deletion accepted: %d %s", rec.Code, rec.Body)
		}
	}
	r := httptest.NewRequest("DELETE", "/api/v1/volumes/"+v.ID, strings.NewReader(`{"version":1,"confirmation":"`+v.ID+`"}`))
	r.Header.Set("X-Requested-With", "fetch")
	if rec := do(h, r); rec.Code != http.StatusConflict {
		t.Fatalf("attached volume deletion: %d %s", rec.Code, rec.Body)
	}
	// Real auth middleware protects all new routes, even if the capability is absent.
	protected := newAuthRouter(t, "bootstrap")
	for _, path := range []string{"/api/v1/volumes", "/api/v1/volumes/vol_x"} {
		if rec := do(protected, httptest.NewRequest("GET", path, nil)); rec.Code != 401 {
			t.Fatal("volume read bypassed auth")
		}
	}
	r = httptest.NewRequest("DELETE", "/api/v1/volumes/vol_x", strings.NewReader(`{}`))
	if rec := do(protected, r); rec.Code != 403 {
		t.Fatal("volume deletion bypassed mutation header")
	}
	r.Header.Set("X-Requested-With", "fetch")
	if rec := do(protected, r); rec.Code != 401 {
		t.Fatal("volume deletion bypassed auth")
	}
}
