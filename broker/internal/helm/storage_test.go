package helm

import (
	"context"
	"encoding/json"
	"io"
	"strings"
	"testing"

	"helm.sh/helm/v3/pkg/action"
	appsv1 "k8s.io/api/apps/v1"
	"k8s.io/apimachinery/pkg/util/yaml"

	"k8s-internal-platform/broker/internal/platform"
)

func TestPersistentChartMountsExistingClaimWithoutOwningIt(t *testing.T) {
	configuration := memoryActionConfig(t)
	a, err := NewAdapter("platform-apps", configuration)
	if err != nil {
		t.Fatal(err)
	}
	r := frozenRevision("app_data", baseSpec())
	r.Spec.Storage = &platform.StorageSpec{Size: "1Gi", MountPath: "/data", VolumeID: "vol_one"}
	r.Frozen.Storage = &platform.StorageIdentity{VolumeID: "vol_one", Claim: platform.VolumeClaimName("vol_one"), UID: "claim-original", Class: platform.ApplicationStorageClass, Size: "1Gi", MountPath: "/data"}
	frozen, err := a.PrepareExecution(r.AppID, r)
	if err != nil {
		t.Fatal(err)
	}
	r.Frozen = &frozen
	if _, err := a.InstallOrUpgrade(context.Background(), r.AppID, r); err != nil {
		t.Fatal(err)
	}
	cfg, _ := configuration("platform-apps")
	rel, err := action.NewGet(cfg).Run(releaseNameFor(r.AppID))
	if err != nil {
		t.Fatal(err)
	}
	decoder := yaml.NewYAMLOrJSONDecoder(strings.NewReader(rel.Manifest), 4096)
	found := false
	for {
		var raw json.RawMessage
		err := decoder.Decode(&raw)
		if err == io.EOF {
			break
		}
		if err != nil {
			t.Fatal(err)
		}
		if len(raw) == 0 {
			continue
		}
		var meta struct {
			Kind string `json:"kind"`
		}
		if json.Unmarshal(raw, &meta) != nil {
			t.Fatal("manifest parse")
		}
		if meta.Kind == "PersistentVolumeClaim" {
			t.Fatal("workload release owns persistent data")
		}
		if meta.Kind != "Deployment" {
			continue
		}
		found = true
		var d appsv1.Deployment
		if err := json.Unmarshal(raw, &d); err != nil {
			t.Fatal(err)
		}
		if d.Spec.Strategy.Type != appsv1.RecreateDeploymentStrategyType || d.Spec.Strategy.RollingUpdate != nil {
			t.Fatal("persistent chart permits surge")
		}
		mounted := false
		for _, v := range d.Spec.Template.Spec.Volumes {
			if v.Name == "application-data" {
				mounted = v.PersistentVolumeClaim != nil && v.PersistentVolumeClaim.ClaimName == r.Frozen.Storage.Claim
			}
		}
		if !mounted {
			t.Fatal("recorded claim was not mounted")
		}
		if !*d.Spec.Template.Spec.Containers[0].SecurityContext.ReadOnlyRootFilesystem {
			t.Fatal("storage weakened container hardening")
		}
	}
	if !found {
		t.Fatal("Deployment missing")
	}
	r.Spec.Replicas = 2
	if _, err := BuildValues(r.AppID, r); err == nil {
		t.Fatal("multiple writers passed adapter guard")
	}
}
