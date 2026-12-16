package httpapi

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"k8s-internal-platform/broker/internal/applications"
	"k8s-internal-platform/broker/internal/auth"
	"k8s-internal-platform/broker/internal/machine"
	"k8s-internal-platform/broker/internal/platform"
	"k8s-internal-platform/broker/internal/store"
)

func TestMachineTokenBoundary(t *testing.T) {
	ctx := context.Background()
	dir := t.TempDir()
	db, err := store.Open(ctx, filepath.Join(dir, "platform.db"))
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	st := store.New(db)
	now := time.Now().UTC()
	db.SetClock(func() time.Time { return now })
	f := applications.Factory{IDs: platform.RandomIDGenerator{}, Clock: platform.SystemClock{}}
	svc := auth.NewService(st, f.IDs, f.Clock, "bootstrap", time.Hour)
	if err := svc.Setup(ctx, "bootstrap", "test-only-password"); err != nil {
		t.Fatal(err)
	}
	cookie, _, err := svc.Login(ctx, "test-only-password")
	if err != nil {
		t.Fatal(err)
	}
	var logs bytes.Buffer
	cfg := Config{Store: st, Machines: st, Auth: svc, Factory: f, Logger: slog.New(slog.NewTextHandler(&logs, nil)), MaintenanceDirectory: dir}
	h := NewRouter(cfg).Handler()
	seed := func(name string) platform.AcceptRequest {
		t.Helper()
		spec := platform.RevisionSpec{Image: "registry.example/project:v1", Replicas: 1, ContainerPort: 8080, Environment: map[string]string{"ENV": "private-value"}}
		req := f.NewCreateRequest(name, spec, name, "hash", "admin", "req")
		if _, err := st.AcceptOperation(ctx, req); err != nil {
			t.Fatal(err)
		}
		if err := st.FreezeExecutionSpec(ctx, req.Revision.ID, platform.FrozenSpec{ImageDigest: "registry.example/project@sha256:" + strings.Repeat("a", 64)}); err != nil {
			t.Fatal(err)
		}
		if err := st.MarkRevisionResult(ctx, req.Revision.ID, platform.RevisionSucceeded); err != nil {
			t.Fatal(err)
		}
		if err := st.TransitionOperation(ctx, req.Op.ID, platform.OperationSucceeded, "ready", ""); err != nil {
			t.Fatal(err)
		}
		return req
	}
	a, b := seed("a"), seed("b")
	app := "/automation/apps/" + a.Application.ID
	other := "/automation/apps/" + b.Application.ID
	call := func(want int, method, path, body, bearer string, admin, csrf bool, key string) *httptest.ResponseRecorder {
		t.Helper()
		req := httptest.NewRequest(method, "/api/v1"+path, strings.NewReader(body))
		if admin {
			req.AddCookie(&http.Cookie{Name: sessionCookieName, Value: cookie})
		}
		if csrf {
			req.Header.Set("X-Requested-With", "test")
		}
		if key != "" {
			req.Header.Set("Idempotency-Key", key)
		}
		if bearer != "" {
			req.Header.Set("Authorization", "Bearer "+bearer)
		}
		if cfg.PrivateNetwork.Profile != "" {
			req.Host = cfg.PrivateNetwork.ManagementHostname
		}
		res := do(h, req)
		if res.Code != want {
			t.Fatalf("%s %s got %d, want %d", method, path, res.Code, want)
		}
		if bearer != "" && strings.Contains(res.Body.String(), bearer) {
			t.Fatal("response discloses bearer")
		}
		return res
	}
	create := func(scope string) string {
		return fmt.Sprintf(`{"label":"pipeline","applicationId":%q,"scope":%q,"lifetimeHours":1}`, a.Application.ID, scope)
	}
	issue := func(scope string) (string, machine.Token) {
		t.Helper()
		res := call(201, "POST", "/tokens", create(scope), "", true, true, "")
		var issued struct {
			Token machine.Token
			Value string
		}
		if err := json.Unmarshal(res.Body.Bytes(), &issued); err != nil {
			t.Fatal(err)
		}
		if _, valid := machine.Hash(issued.Value); !valid || issued.Token.Scope != scope || issued.Token.IssuedBy == "" || issued.Token.ApplicationID != a.Application.ID || res.Header().Get("Cache-Control") != "no-store" {
			t.Fatal("invalid issued credential or headers")
		}
		return issued.Value, issued.Token
	}
	call(401, "POST", "/tokens", create("read"), "", false, true, "")
	call(403, "POST", "/tokens", create("read"), "", true, false, "")
	for _, body := range []string{create("admin"), create("read") + "{}", strings.Replace(create("read"), ":1}", ":0}", 1), strings.Replace(create("read"), ":1}", ":2161}", 1), strings.Repeat(" ", 4096) + create("read")} {
		call(400, "POST", "/tokens", body, "", true, true, "")
	}
	call(409, "POST", "/tokens", strings.Replace(create("deploy"), a.Application.ID, "missing", 1), "", true, true, "")
	reader, _ := issue("read")
	writer, metadata := issue("deploy")
	if reader == writer {
		t.Fatal("credentials reused")
	}
	list := call(200, "GET", "/tokens", "", "", true, false, "").Body.String()
	for _, secret := range []string{reader, writer} {
		hash := sha256.Sum256([]byte(secret))
		if strings.Contains(list, secret) || strings.Contains(list, hex.EncodeToString(hash[:])) || strings.Contains(list, "hash") || strings.Contains(list, "value") {
			t.Fatal("credential material in metadata")
		}
	}
	for _, path := range []string{"/tokens", "/auth/me", "/apps", "/apps/" + a.Application.ID, "/apps/" + a.Application.ID + "/revisions", "/apps/" + a.Application.ID + "/logs", "/registry-credentials", "/secrets", "/system", "/network", "/volumes", "/operations/" + a.Op.ID} {
		call(401, "GET", path, "", writer, false, true, "")
		call(401, "GET", path, "", writer, true, true, "")
	}
	for _, path := range []string{"/tokens", "/apps", "/apps/" + b.Application.ID + "/restart", "/secrets", "/images/inspect"} {
		call(401, "POST", path, "{}", writer, false, true, "key")
	}
	for _, bad := range []string{"", "bootstrap", cookie, machine.Generate(), writer + "x", metadata.ID} {
		call(401, "GET", app, "", bad, false, false, "")
	}
	req := httptest.NewRequest("GET", "/api/v1"+app, nil)
	req.Header.Add("Authorization", "Bearer "+writer)
	req.Header.Add("Authorization", "Bearer "+reader)
	if do(h, req).Code != 401 {
		t.Fatal("ambiguous token accepted")
	}
	call(401, "GET", app, "", writer, true, false, "")
	call(401, "DELETE", "/auth/session", "", writer, true, true, "")
	call(401, "POST", "/auth/session", "{}", writer, false, true, "")
	call(200, "GET", "/auth/me", "", "", true, false, "")
	call(401, "GET", app, "", "", true, false, "")
	call(403, "GET", other, "", writer, false, false, "")
	call(403, "GET", "/automation/apps/unknown", "", writer, false, false, "")
	call(200, "GET", app, "", reader, false, false, "")
	call(404, "GET", app+"/operations/"+b.Op.ID, "", writer, false, false, "")
	call(404, "GET", app+"/operations/missing", "", writer, false, false, "")
	digest := "sha256:" + strings.Repeat("b", 64)
	body := fmt.Sprintf(`{"version":1,"digest":%q}`, digest)
	deploy := app + "/deployments"
	call(403, "POST", other+"/deployments", body, writer, false, false, "ci")
	call(403, "POST", deploy, body, reader, false, false, "ci")
	call(400, "POST", deploy, body, writer, false, false, "")
	call(400, "POST", deploy, body, writer, false, false, strings.Repeat("k", 201))
	for _, bad := range []string{"{}", body + " null", strings.Replace(body, digest, "latest", 1), strings.Replace(body, digest, "other.example/other@"+digest, 1), strings.Replace(body, "}", `,"secretRefs":[]}`, 1), strings.Replace(body, "}", `,"replicas":2}`, 1), strings.Replace(body, "}", `,"registryCredentialId":"another"}`, 1), fmt.Sprintf(`{%q:1}`, writer)} {
		call(400, "POST", deploy, bad, writer, false, false, "ci")
	}
	call(412, "POST", deploy, strings.Replace(body, ":1,", ":9,", 1), writer, false, false, "ci")
	if err := os.WriteFile(filepath.Join(dir, "request"), []byte("maintenance"), 0600); err != nil {
		t.Fatal(err)
	}
	call(503, "POST", deploy, body, writer, false, false, "ci")
	call(503, "POST", "/tokens", create("deploy"), "", true, true, "")
	if err := os.Remove(filepath.Join(dir, "request")); err != nil {
		t.Fatal(err)
	}
	first := call(202, "POST", deploy, body, writer, false, false, "ci")
	var accepted struct{ OperationID string }
	if err := json.Unmarshal(first.Body.Bytes(), &accepted); err != nil {
		t.Fatal(err)
	}
	if first.Header().Get("Location") != "/api/v1"+app+"/operations/"+accepted.OperationID {
		t.Fatal("operation escaped the scoped API")
	}
	replay := call(202, "POST", deploy, body, writer, false, false, "ci")
	if !strings.Contains(replay.Body.String(), accepted.OperationID) || !strings.Contains(replay.Body.String(), `"deduplicated":true`) {
		t.Fatal("lost idempotency")
	}
	call(409, "POST", deploy, strings.Replace(body, digest, "sha256:"+strings.Repeat("c", 64), 1), writer, false, false, "ci")
	second, _ := issue("deploy")
	call(412, "POST", deploy, body, second, false, false, "ci")                                   // Stale input cannot replay the first writer's key.
	call(409, "POST", deploy, strings.Replace(body, ":1,", ":2,", 1), second, false, false, "ci") // Current version, but still locked.
	poll := call(200, "GET", app+"/operations/"+accepted.OperationID, "", reader, false, false, "")
	for _, unsafe := range []string{"events", "private-value", "recoveryOutcome", "secret", "requestId"} {
		if strings.Contains(poll.Body.String(), unsafe) {
			t.Fatal("overbroad polling response")
		}
	}
	_, rev, err := st.GetApplicationWithRevision(ctx, a.Application.ID)
	if err != nil || rev.Actor != metadata.Actor() || rev.Spec.Image != "registry.example/project@"+digest || rev.Spec.Environment["ENV"] != "private-value" || rev.Spec.Replicas != 1 {
		t.Fatal("unexpected submitted revision")
	}
	call(403, "DELETE", "/tokens/"+metadata.ID, "", "", true, false, "")
	call(401, "DELETE", "/tokens/"+metadata.ID, "", writer, false, true, "")
	for range 2 {
		call(204, "DELETE", "/tokens/"+metadata.ID, "", "", true, true, "")
	}
	call(401, "POST", deploy, body, writer, false, false, "ci")
	call(200, "GET", app, "", reader, false, false, "")
	cfg.PrivateNetwork = homeConfig()
	h = NewRouter(cfg).Handler()
	call(403, "POST", "/tokens", create("deploy"), "", true, true, "")
	call(401, "GET", app, "", reader, false, false, "")
	cfg.PrivateNetwork = PrivateNetwork{}
	h = NewRouter(cfg).Handler()
	now = now.Add(time.Hour)
	call(401, "GET", app, "", reader, false, false, "")
	call(401, "POST", deploy, body, second, false, false, "ci")
	for _, value := range []string{reader, writer, second} {
		if strings.Contains(logs.String(), value) {
			t.Fatal("credential in broker logs")
		}
	}
}
