package httpapi

import (
	"context"
	"encoding/json"
	"k8s-internal-platform/broker/internal/applications"
	"k8s-internal-platform/broker/internal/auth"
	"k8s-internal-platform/broker/internal/platform"
	"k8s-internal-platform/broker/internal/store"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"
)

func homeConfig() PrivateNetwork {
	return PrivateNetwork{Profile: "home-http", Scheme: "http", Port: 8080, Address: "192.168.10.5", ManagementHostname: "192.168.10.5", ApplicationDomain: "kip-123456abcdef.local", Subnet: "192.168.10.0/24", Interface: "eth0"}
}

func TestHomeHTTPSetupAuthenticationAndHostIsolation(t *testing.T) {
	db, err := store.Open(context.Background(), t.TempDir()+"/db")
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	st := store.New(db)
	svc := auth.NewService(st, platform.RandomIDGenerator{}, platform.SystemClock{}, "test-bootstrap", time.Hour)
	router := NewRouter(Config{Store: st, Auth: svc, Factory: applications.Factory{IDs: platform.RandomIDGenerator{}, Clock: platform.SystemClock{}}, PrivateIngressEnabled: true, PrivateNetwork: homeConfig(), Logger: discardLogger()})
	call := func(method, path, body, host, origin string, cookie *http.Cookie) *httptest.ResponseRecorder {
		req := httptest.NewRequest(method, "http://192.168.10.5:8080"+path, strings.NewReader(body))
		req.Host = host
		req.Header.Set("Origin", origin)
		req.Header.Set("X-Requested-With", "fetch")
		if path == "/api/v1/setup" {
			req.Header.Set("Authorization", "Bearer test-bootstrap")
		}
		req.Header.Set("Idempotency-Key", "create-test")
		if strings.Contains(body, `"name":"other"`) {
			req.Header.Set("Idempotency-Key", "other-create")
		}
		if cookie != nil {
			req.AddCookie(cookie)
		}
		return do(router.Handler(), req)
	}
	if rec := call("POST", "/api/v1/setup", `{"password":"test-home-password"}`, "192.168.10.5:8080", "http://192.168.10.5:8080", nil); rec.Code != 201 {
		t.Fatal(rec.Code, rec.Body.String())
	}
	login := call("POST", "/api/v1/auth/session", `{"password":"test-home-password"}`, "192.168.10.5:8080", "http://192.168.10.5:8080", nil)
	if login.Code != 204 || len(login.Result().Cookies()) != 1 {
		t.Fatal(login.Code, login.Body.String())
	}
	cookie := login.Result().Cookies()[0]
	if cookie.Secure || !cookie.HttpOnly || cookie.Domain != "" {
		t.Fatal("wrong HTTP session", cookie)
	}
	for _, pair := range [][2]string{{"app-test-kip-123456abcdef.local:8080", ""}, {"192.168.10.5:8080", "http://app-test-kip-123456abcdef.local:8080"}, {"192.168.10.5:8080", "null"}} {
		rec := call("GET", "/api/v1/auth/me", "", pair[0], pair[1], cookie)
		if rec.Code == 200 {
			t.Fatalf("cross-origin accepted: %v", pair)
		}
	}
	rec := call("POST", "/api/v1/apps", `{"name":"notes","image":"example.com/demo:v1","containerPort":8080,"profile":"http"}`, "192.168.10.5:8080", "http://192.168.10.5:8080", cookie)
	if rec.Code != 202 {
		t.Fatal(rec.Code, rec.Body.String())
	}
	var accepted struct {
		ApplicationID string `json:"applicationId"`
	}
	if err := json.Unmarshal(rec.Body.Bytes(), &accepted); err != nil {
		t.Fatal(err)
	}
	_, rev, err := st.GetApplicationWithRevision(context.Background(), accepted.ApplicationID)
	if err != nil {
		t.Fatal(err)
	}
	if !rev.Spec.Exposure.Managed || rev.Spec.Exposure.Hostname != "app-notes-kip-123456abcdef.local" {
		t.Fatal(rev.Spec.Exposure)
	}
	url := homeConfig().applicationURL(rev.Spec.Exposure.Hostname)
	if url != "http://app-notes-kip-123456abcdef.local:8080/" {
		t.Fatal(url)
	}
	// The deterministic name remains reserved transactionally against other apps.
	conflict := call("POST", "/api/v1/apps", `{"name":"other","image":"example.com/demo:v1","containerPort":8080,"profile":"http","exposure":{"mode":"lan","hostname":"app-notes-kip-123456abcdef.local"}}`, "192.168.10.5:8080", "", cookie)
	if conflict.Code != 409 {
		t.Fatal(conflict.Code, conflict.Body.String())
	}
}

func TestHomeNetworkValidationAndSecureCookiePrefix(t *testing.T) {
	valid := homeConfig()
	if err := valid.Validate(); err != nil {
		t.Fatal(err)
	}
	for _, change := range []func(*PrivateNetwork){func(n *PrivateNetwork) { n.Address = "0.0.0.0" }, func(n *PrivateNetwork) { n.ManagementHostname = "platform.local" }, func(n *PrivateNetwork) { n.Subnet = "192.168.2.0/24" }, func(n *PrivateNetwork) { n.ApplicationDomain = "arbitrary.example" }, func(n *PrivateNetwork) { n.Interface = "../eth0" }, func(n *PrivateNetwork) { n.Profile = "public" }} {
		n := valid
		change(&n)
		if n.Validate() == nil {
			t.Fatal("invalid home configuration accepted", n)
		}
	}
	n := valid
	n.Profile = "home-https"
	n.Scheme = "https"
	n.ManagementHostname = "platform-kip-123456abcdef.local"
	n.Port = 8443
	if err := n.Validate(); err != nil {
		t.Fatal(err)
	}
	router := NewRouter(Config{PrivateNetwork: n, SecureCookies: true})
	cookie := router.sessionCookie("value", time.Now().Add(time.Hour))
	if cookie.Name != "__Host-platform_session" || !cookie.Secure || cookie.Domain != "" || cookie.Path != "/" {
		t.Fatal(cookie)
	}
}

func TestHomeAccessRequiresFreshMatchingGatewayObservation(t *testing.T) {
	ctx := context.Background()
	db, err := store.Open(ctx, t.TempDir()+"/db")
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	st := store.New(db)
	factory := applications.Factory{IDs: platform.RandomIDGenerator{}, Clock: platform.SystemClock{}}
	input := applications.CreateInput{Name: "observation", Image: "example.com/demo:v1", ContainerPort: 8080, Profile: "http", Exposure: platform.Exposure{Mode: platform.ExposureLAN, Hostname: "app-observation-kip-123456abcdef.local", Managed: true}}
	// Use the same factory and atomic store operation as ordinary acceptance.
	spec, err := applications.ValidateCreate(input)
	if err != nil {
		t.Fatal(err)
	}
	accepted, err := st.AcceptOperation(ctx, factory.NewCreateRequest(input.Name, spec, "observation-key", "body-hash", "admin", "request"))
	if err != nil {
		t.Fatal(err)
	}
	app, err := st.GetApplication(ctx, accepted.ApplicationID)
	if err != nil {
		t.Fatal(err)
	}
	now := time.Now().UTC()
	for _, tc := range []struct{ name, at, owner, applied, want string }{
		{"matching", now.Format(time.RFC3339Nano), app.ID, "7", "published"},
		{"stale", now.Add(-time.Minute).Format(time.RFC3339Nano), app.ID, "7", "unavailable"},
		{"future", now.Add(time.Minute).Format(time.RFC3339Nano), app.ID, "7", "unavailable"},
		{"wrong app", now.Format(time.RFC3339Nano), "other", "7", "pending"},
		{"unapplied", now.Format(time.RFC3339Nano), app.ID, "6", "pending"},
	} {
		t.Run(tc.name, func(t *testing.T) {
			f := &networkFake{current: platform.NetworkSnapshot{Policy: platform.NetworkPolicy{Version: "7"}, Status: map[string]any{"state": "ready", "observedAt": tc.at, "appliedVersion": tc.applied, "names": map[string]any{spec.Exposure.Hostname: map[string]any{"applicationId": tc.owner, "state": "published"}}}}}
			r := NewRouter(Config{Store: st, PrivateNetwork: homeConfig(), Network: f})
			access, err := r.applicationAccess(ctx, app)
			if err != nil {
				t.Fatal(err)
			}
			if access["discoveryState"] != tc.want {
				t.Fatal(access)
			}
		})
	}
}
