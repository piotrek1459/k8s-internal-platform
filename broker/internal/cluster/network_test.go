package cluster

import (
	"context"
	"errors"
	"testing"

	"k8s-internal-platform/broker/internal/platform"
	corev1 "k8s.io/api/core/v1"
	metav1 "k8s.io/apimachinery/pkg/apis/meta/v1"
	"k8s.io/client-go/kubernetes/fake"
)

func TestNetworkPolicyUsesOwnedObjectsAndResourceVersion(t *testing.T) {
	ctx := context.Background()
	policy := &corev1.ConfigMap{ObjectMeta: metav1.ObjectMeta{Name: "platform-home-access", Namespace: networkNamespace, ResourceVersion: "17", Labels: map[string]string{"app.kubernetes.io/part-of": "k8s-internal-platform", "platform.local/installation-id": "123456abcdef"}}, Data: map[string]string{"policy.json": `{"managementCIDRs":["192.168.10.0/24"],"applicationCIDRs":["192.168.10.0/24"]}`}}
	cs := fake.NewSimpleClientset(policy)
	c := (&Client{cs: cs}).WithNetworkIdentity("123456abcdef")
	snapshot, err := c.ReadNetwork(ctx)
	if err != nil {
		t.Fatal(err)
	}
	if snapshot.Policy.Version != "17" || snapshot.Status["state"] != "pending" {
		t.Fatal(snapshot)
	}
	stale := snapshot.Policy
	stale.Version = "16"
	if _, err = c.UpdateNetwork(ctx, stale); !hasNetworkError(err, platform.CodeVersionConflict) {
		t.Fatal("stale update was not refused", err)
	}
	if _, err = c.UpdateNetwork(ctx, snapshot.Policy); err != nil {
		t.Fatal(err)
	}
	foreign := policy.DeepCopy()
	foreign.Labels["app.kubernetes.io/part-of"] = "unrelated"
	if _, err = cs.CoreV1().ConfigMaps(networkNamespace).Update(ctx, foreign, metav1.UpdateOptions{}); err != nil {
		t.Fatal(err)
	}
	if _, err = c.ReadNetwork(ctx); !hasNetworkError(err, platform.CodeConflict) {
		t.Fatal("foreign object was read", err)
	}
	if _, err = c.UpdateNetwork(ctx, snapshot.Policy); !hasNetworkError(err, platform.CodeConflict) {
		t.Fatal("foreign object was modified", err)
	}
}

func hasNetworkError(err error, code platform.ErrorCode) bool {
	var domain *platform.Error
	return errors.As(err, &domain) && domain.Code == code
}
