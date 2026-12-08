package httpapi

import (
	"context"
	"net/http"
	"testing"

	"k8s-internal-platform/broker/internal/platform"
)

func TestCreateStorageReservesServerOwnedIdentity(t *testing.T) {
	s := newFakeStore()
	var accepted platform.AcceptRequest
	s.accept = func(_ context.Context, r platform.AcceptRequest) (platform.AcceptResult, error) {
		accepted = r
		return platform.AcceptResult{ApplicationID: r.Application.ID, OperationID: r.Op.ID, State: platform.OperationQueued}, nil
	}
	h := newTestRouter(s, nil)
	r := postApp(t, h, `{"name":"notes","image":"example/app:v1","containerPort":8080,"profile":"http","exposure":{"mode":"internal"},"storage":{"size":"1Gi","mountPath":"/data"}}`, "storage-key")
	if r.Code != http.StatusAccepted || accepted.Volume == nil || accepted.Revision.Spec.Storage == nil || accepted.Volume.AppID != accepted.Application.ID || accepted.Volume.CreationNonce == "" {
		t.Fatalf("storage acceptance: %d %s %+v", r.Code, r.Body, accepted)
	}
	for _, field := range []string{`"claimName":"foreign"`, `"volumeId":"foreign"`, `"creationNonce":"foreign"`} {
		body := `{"name":"notes","image":"example/app:v1","containerPort":8080,"profile":"http","exposure":{"mode":"internal"},"storage":{"size":"1Gi","mountPath":"/data",` + field + `}}`
		if r := postApp(t, h, body, "bad-key"); r.Code != 400 {
			t.Fatalf("client chose a volume identity: %d %s", r.Code, r.Body)
		}
	}
}
