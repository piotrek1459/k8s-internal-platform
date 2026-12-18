package cluster

import (
	"context"
	"testing"

	corev1 "k8s.io/api/core/v1"
	metav1 "k8s.io/apimachinery/pkg/apis/meta/v1"
	"k8s.io/client-go/kubernetes/fake"
)

func TestWorkloadTotalsRequireControllerChain(t *testing.T) {
	d, rs, pod := diagnosticObjects()
	count := int32(2)
	d.Spec.Replicas = &count
	d.Status.ReadyReplicas = 1
	unowned := d.DeepCopy()
	unowned.Name = "other"
	unowned.UID = "other"
	unowned.Annotations = nil
	other := pod.DeepCopy()
	other.Name = "fake"
	other.UID = "fake"
	other.OwnerReferences[0].UID = "other"
	other.Status.ContainerStatuses[0].RestartCount = 500
	deleted := pod.DeepCopy()
	deleted.Name = "removed"
	deleted.UID = "removed"
	now := metav1.Now()
	deleted.DeletionTimestamp = &now
	cs := fake.NewSimpleClientset(d, unowned, rs, pod, other, deleted)
	totals, err := NewWithClientset(cs, ns).WorkloadTotals(context.Background())
	if err != nil || totals.Desired != 2 || totals.Ready != 1 || totals.Restarts != 1 {
		t.Fatal(totals, err)
	}
	if len(cs.Actions()) != 3 {
		t.Fatal("expected a bounded deployment, ReplicaSet and Pod inventory")
	}
}

func TestScrapeVerifierReadsOnlyNamedImmutableConfig(t *testing.T) {
	for _, valid := range []bool{false, true} {
		config := &corev1.ConfigMap{ObjectMeta: metav1.ObjectMeta{Name: "prometheus", Namespace: "observability",
			Labels: map[string]string{"platform.local/installation-id": "test"}},
			Immutable: ptrBool(valid), Data: map[string]string{"scrape.sha256": "fixture"}}
		cs := fake.NewSimpleClientset(config)
		digest, err := NewWithClientset(cs, ns).ScrapeDigest(context.Background())
		if (err == nil) != valid || valid && digest != "fixture" {
			t.Fatal("invalid scrape verifier handling")
		}
		wantReads := 1
		if valid {
			wantReads++
			if _, err := NewWithClientset(cs, ns).WithNetworkIdentity("other").ScrapeDigest(context.Background()); err == nil {
				t.Fatal("foreign home installation accepted")
			}
		}
		actions := cs.Actions()
		if len(actions) != wantReads {
			t.Fatal("unexpected number of verifier reads")
		}
		for _, action := range actions {
			if action.GetNamespace() != "observability" || !action.Matches("get", "configmaps") {
				t.Fatal("unexpected RBAC scope")
			}
		}
	}
}
