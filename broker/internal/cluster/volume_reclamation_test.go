package cluster

import (
	"context"

	appsv1 "k8s.io/api/apps/v1"
	corev1 "k8s.io/api/core/v1"
	metav1 "k8s.io/apimachinery/pkg/apis/meta/v1"
	"k8s.io/apimachinery/pkg/runtime"
	"k8s.io/client-go/kubernetes/fake"
	ktesting "k8s.io/client-go/testing"
	"testing"
)

func TestReclamationUsesUIDAndVersionAndWaitsForPV(t *testing.T) {
	ctx := context.Background()
	v, pvc, pv, sc := volumeFixture()
	v.PVCUID = string(pvc.UID)
	v.PVName = pv.Name
	v.PVUID = string(pv.UID)
	v.AppID = ""
	v.DeletionSubmitted = true
	pvc.ResourceVersion = "42"
	pv.Spec.PersistentVolumeReclaimPolicy = corev1.PersistentVolumeReclaimDelete
	pv.Annotations = map[string]string{"pv.kubernetes.io/provisioned-by": "rancher.io/local-path"}
	cs := fake.NewClientset(pvc, pv, sc)
	c := NewWithClientset(cs, "platform-apps")
	deleted := false
	cs.PrependReactor("delete", "persistentvolumeclaims", func(a ktesting.Action) (bool, runtime.Object, error) {
		opts := a.(ktesting.DeleteAction).GetDeleteOptions()
		if opts.Preconditions == nil || *opts.Preconditions.UID != pvc.UID || *opts.Preconditions.ResourceVersion != "42" {
			t.Fatal("unguarded deletion")
		}
		deleted = true
		return false, nil, nil
	})
	done, err := c.ReclaimVolume(ctx, v)
	if err != nil || done || !deleted {
		t.Fatalf("claim submission: %v %v", done, err)
	}
	done, err = c.ReclaimVolume(ctx, v)
	if err != nil || done {
		t.Fatal("PV still present was reported reclaimed")
	}
	if err := cs.CoreV1().PersistentVolumes().Delete(ctx, pv.Name, metav1.DeleteOptions{}); err != nil {
		t.Fatal(err)
	}
	done, err = c.ReclaimVolume(ctx, v)
	if err != nil || !done {
		t.Fatalf("verified deletion: %v %v", done, err)
	}
	for _, a := range cs.Actions() {
		if a.GetResource().Resource == "persistentvolumes" && a.GetVerb() != "get" {
			if a.GetVerb() != "delete" {
				t.Fatal("broker mutated PV")
			}
		}
	}
}

func TestReclamationRefusesForeignIdentityConsumersAndPolicies(t *testing.T) {
	for _, kind := range []string{"claim-replacement", "pv-replacement", "nonce", "retain-policy", "foreign-provisioner", "controller", "finalizer"} {
		t.Run(kind, func(t *testing.T) {
			ctx := context.Background()
			v, pvc, pv, sc := volumeFixture()
			v.PVCUID = string(pvc.UID)
			v.PVName = pv.Name
			v.PVUID = string(pv.UID)
			v.AppID = ""
			v.DeletionSubmitted = true
			pvc.ResourceVersion = "42"
			pv.Spec.PersistentVolumeReclaimPolicy = corev1.PersistentVolumeReclaimDelete
			pv.Annotations = map[string]string{"pv.kubernetes.io/provisioned-by": "rancher.io/local-path"}
			objects := []runtime.Object{pvc, pv, sc}
			switch kind {
			case "claim-replacement":
				pvc.UID = "foreign"
			case "pv-replacement":
				pv.UID = "foreign"
			case "nonce":
				pvc.Annotations[volumeIntentAnnotation] = "foreign"
			case "retain-policy":
				pv.Spec.PersistentVolumeReclaimPolicy = corev1.PersistentVolumeReclaimRetain
			case "foreign-provisioner":
				pv.Annotations["pv.kubernetes.io/provisioned-by"] = "other"
			case "controller":
				dep := &appsv1.Deployment{ObjectMeta: metav1.ObjectMeta{Name: "foreign", Namespace: "platform-apps"}, Spec: appsv1.DeploymentSpec{Replicas: new(int32), Template: corev1.PodTemplateSpec{Spec: corev1.PodSpec{Volumes: []corev1.Volume{{Name: "data", VolumeSource: corev1.VolumeSource{PersistentVolumeClaim: &corev1.PersistentVolumeClaimVolumeSource{ClaimName: v.PVCName}}}}}}}}
				objects = append(objects, dep)
			case "finalizer":
				now := metav1.Now()
				pvc.DeletionTimestamp = &now
				pvc.Finalizers = []string{"test.example/hold"}
			}
			cs := fake.NewClientset(objects...)
			done, err := NewWithClientset(cs, "platform-apps").ReclaimVolume(ctx, v)
			if done || (kind != "finalizer" && err == nil) {
				t.Fatalf("unsafe completion: %v %v", done, err)
			}
			for _, a := range cs.Actions() {
				if a.GetVerb() == "delete" {
					t.Fatal("unsafe claim was deleted")
				}
			}
		})
	}
}

func TestReuseAndUpdateRefuseIdleForeignControllerBeforeMutation(t *testing.T) {
	for _, existing := range []bool{false, true} {
		t.Run(map[bool]string{false: "new-reused-app", true: "existing-app"}[existing], func(t *testing.T) {
			v, _, _, _ := volumeFixture()
			foreign := &appsv1.Deployment{ObjectMeta: metav1.ObjectMeta{Name: "foreign", Namespace: "platform-apps", UID: "foreign-uid"}, Spec: appsv1.DeploymentSpec{Replicas: new(int32), Template: corev1.PodTemplateSpec{Spec: corev1.PodSpec{Volumes: []corev1.Volume{{Name: "data", VolumeSource: corev1.VolumeSource{PersistentVolumeClaim: &corev1.PersistentVolumeClaimVolumeSource{ClaimName: v.PVCName}}}}}}}}
			objects := []runtime.Object{foreign}
			if existing {
				objects = append(objects, volumeDeployment())
			}
			cs := fake.NewClientset(objects...)
			if err := NewWithClientset(cs, "platform-apps").QuiesceVolume(context.Background(), v.AppID, v); err == nil {
				t.Fatal("idle foreign writer controller was accepted")
			}
			for _, a := range cs.Actions() {
				if a.GetVerb() == "patch" || a.GetVerb() == "delete" {
					t.Fatal("workload mutated before foreign controller refusal")
				}
			}
		})
	}
}
