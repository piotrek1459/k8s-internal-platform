package cluster

import (
	"context"
	"errors"
	"testing"
	"time"

	appsv1 "k8s.io/api/apps/v1"
	corev1 "k8s.io/api/core/v1"
	storagev1 "k8s.io/api/storage/v1"
	"k8s.io/apimachinery/pkg/api/resource"
	metav1 "k8s.io/apimachinery/pkg/apis/meta/v1"
	"k8s.io/apimachinery/pkg/runtime"
	"k8s.io/apimachinery/pkg/types"
	"k8s.io/client-go/kubernetes/fake"
	ktesting "k8s.io/client-go/testing"

	"k8s-internal-platform/broker/internal/platform"
)

func volumeFixture() (platform.Volume, *corev1.PersistentVolumeClaim, *corev1.PersistentVolume, *storagev1.StorageClass) {
	v := platform.Volume{ID: "vol_one", PVCName: "data-vol-one", StorageClass: "local-path", RequestedSize: "1Gi", MountPath: "/data", AppID: "app_one", CreationNonce: "persisted-intent"}
	sc := &storagev1.StorageClass{ObjectMeta: metav1.ObjectMeta{Name: "local-path"}, Provisioner: "rancher.io/local-path"}
	claim := &corev1.PersistentVolumeClaim{ObjectMeta: metav1.ObjectMeta{Name: v.PVCName, Namespace: "platform-apps", UID: "claim-original", Labels: map[string]string{volumeIDLabel: v.ID, "app.kubernetes.io/part-of": "k8s-internal-platform", "app.kubernetes.io/managed-by": "k8s-internal-platform"}, Annotations: map[string]string{volumeIntentAnnotation: v.CreationNonce}},
		Spec: corev1.PersistentVolumeClaimSpec{StorageClassName: &v.StorageClass, AccessModes: []corev1.PersistentVolumeAccessMode{corev1.ReadWriteOnce}, Resources: corev1.VolumeResourceRequirements{Requests: corev1.ResourceList{corev1.ResourceStorage: resource.MustParse("1Gi")}}, VolumeName: "pv-original"}, Status: corev1.PersistentVolumeClaimStatus{Phase: corev1.ClaimBound}}
	pv := &corev1.PersistentVolume{ObjectMeta: metav1.ObjectMeta{Name: "pv-original", UID: "pv-original-uid"}, Spec: corev1.PersistentVolumeSpec{StorageClassName: v.StorageClass, ClaimRef: &corev1.ObjectReference{Namespace: "platform-apps", Name: v.PVCName, UID: claim.UID}}}
	return v, claim, pv, sc
}

func TestClaimLostCreateResponseReusesMatchingIntent(t *testing.T) {
	v, pvc, pv, sc := volumeFixture()
	cs := fake.NewClientset(pvc, pv, sc)
	c := NewWithClientset(cs, "platform-apps")
	o, err := c.EnsureClaim(context.Background(), v)
	if err != nil || o.PVCUID != string(pvc.UID) {
		t.Fatalf("matching creation intent not recovered: %+v %v", o, err)
	}
	for _, a := range cs.Actions() {
		if a.GetVerb() == "create" || a.GetVerb() == "update" {
			t.Fatal("matching claim was recreated")
		}
	}
}

func TestClaimCreationIntentIsPersistedBeforeCreate(t *testing.T) {
	v, _, _, sc := volumeFixture()
	cs := fake.NewClientset(sc)
	cs.PrependReactor("create", "persistentvolumeclaims", func(a ktesting.Action) (bool, runtime.Object, error) {
		p := a.(ktesting.CreateAction).GetObject().(*corev1.PersistentVolumeClaim)
		p.UID = "created-uid"
		if p.Annotations[volumeIntentAnnotation] != v.CreationNonce || p.Labels[volumeIDLabel] != v.ID || len(p.OwnerReferences) != 0 {
			t.Fatal("unsafe claim creation metadata")
		}
		return false, nil, nil
	})
	o, err := NewWithClientset(cs, "platform-apps").EnsureClaim(context.Background(), v)
	if err != nil || o.PVCUID != "created-uid" || o.PVUID != "" {
		t.Fatalf("pending first-consumer claim: %+v %v", o, err)
	}
}

func TestClaimIdentityAndOwnershipFailuresNeverRecreate(t *testing.T) {
	for _, kind := range []string{"replacement", "foreign", "wrong-intent", "owned-by-deployment", "class", "lost-binding", "replaced-pv", "missing"} {
		t.Run(kind, func(t *testing.T) {
			v, pvc, pv, sc := volumeFixture()
			v.PVCUID = string(pvc.UID)
			v.PVName = pv.Name
			v.PVUID = string(pv.UID)
			objects := []runtime.Object{pvc, pv, sc}
			switch kind {
			case "replacement":
				pvc.UID = "replacement"
			case "foreign":
				pvc.Labels[volumeIDLabel] = "other"
			case "wrong-intent":
				pvc.Annotations[volumeIntentAnnotation] = "other"
			case "owned-by-deployment":
				pvc.OwnerReferences = []metav1.OwnerReference{{Kind: "Deployment", Name: "app"}}
			case "class":
				sc.Provisioner = "foreign"
			case "lost-binding":
				pvc.Spec.VolumeName = ""
			case "replaced-pv":
				pv.UID = "changed"
			case "missing":
				objects = []runtime.Object{sc, pv}
			}
			cs := fake.NewClientset(objects...)
			_, err := NewWithClientset(cs, "platform-apps").EnsureClaim(context.Background(), v)
			if err == nil {
				t.Fatal("unsafe claim accepted")
			}
			for _, a := range cs.Actions() {
				if a.GetVerb() == "create" {
					t.Fatal("failed identity check allocated replacement storage")
				}
			}
		})
	}
}

func TestVolumeQuiescenceRejectsForeignConsumersBeforeMutation(t *testing.T) {
	v, _, _, _ := volumeFixture()
	dep := volumeDeployment()
	pod := &corev1.Pod{ObjectMeta: metav1.ObjectMeta{Name: "foreign", Namespace: "platform-apps", Labels: map[string]string{appIDLabel: v.AppID}}, Spec: corev1.PodSpec{Volumes: []corev1.Volume{{Name: "data", VolumeSource: corev1.VolumeSource{PersistentVolumeClaim: &corev1.PersistentVolumeClaimVolumeSource{ClaimName: v.PVCName}}}}}}
	cs := fake.NewClientset(dep, pod)
	err := NewWithClientset(cs, "platform-apps").QuiesceVolume(context.Background(), v.AppID, v)
	if err == nil {
		t.Fatal("label-only consumer was trusted")
	}
	for _, a := range cs.Actions() {
		if a.GetVerb() == "patch" {
			t.Fatal("deployment mutated before ownership refusal")
		}
	}
}

func volumeDeployment() *appsv1.Deployment {
	replicas := int32(1)
	return &appsv1.Deployment{ObjectMeta: metav1.ObjectMeta{Name: releaseFor("app_one"), Namespace: "platform-apps", UID: "deployment-uid", ResourceVersion: "1", Annotations: map[string]string{"meta.helm.sh/release-name": releaseFor("app_one"), "meta.helm.sh/release-namespace": "platform-apps"}, Labels: map[string]string{appIDLabel: "app_one", "app.kubernetes.io/instance": releaseFor("app_one"), "app.kubernetes.io/managed-by": "Helm", "app.kubernetes.io/part-of": "k8s-internal-platform"}}, Spec: appsv1.DeploymentSpec{Replicas: &replicas}}
}

func TestVolumeQuiescenceWaitsForActualConsumerTermination(t *testing.T) {
	v, _, _, _ := volumeFixture()
	dep := volumeDeployment()
	controller := true
	rs := &appsv1.ReplicaSet{ObjectMeta: metav1.ObjectMeta{Name: "rs", Namespace: "platform-apps", UID: "rs-uid", OwnerReferences: []metav1.OwnerReference{{Kind: "Deployment", Name: dep.Name, UID: dep.UID, Controller: &controller}}}}
	rs.Spec.Replicas = new(int32)
	pod := &corev1.Pod{ObjectMeta: metav1.ObjectMeta{Name: "writer", Namespace: "platform-apps", UID: types.UID("pod-uid"), Labels: map[string]string{appIDLabel: v.AppID}, OwnerReferences: []metav1.OwnerReference{{Kind: "ReplicaSet", Name: rs.Name, UID: rs.UID, Controller: &controller}}}, Spec: corev1.PodSpec{Volumes: []corev1.Volume{{Name: "data", VolumeSource: corev1.VolumeSource{PersistentVolumeClaim: &corev1.PersistentVolumeClaimVolumeSource{ClaimName: v.PVCName}}}}}}
	cs := fake.NewClientset(dep, rs, pod)
	c := NewWithClientset(cs, "platform-apps")
	ctx, cancel := context.WithTimeout(context.Background(), 15*time.Millisecond)
	defer cancel()
	if err := c.QuiesceVolume(ctx, v.AppID, v); err == nil {
		t.Fatal("running writer was treated as detached")
	}
	if err := c.VerifyVolumeUnused(context.Background(), v); err == nil {
		t.Fatal("live reference accepted as unused")
	}
	if err := cs.CoreV1().Pods("platform-apps").Delete(context.Background(), pod.Name, metav1.DeleteOptions{}); err != nil {
		t.Fatal(err)
	}
	if err := c.QuiesceVolume(context.Background(), v.AppID, v); err != nil {
		t.Fatal(err)
	}
	if err := c.VerifyVolumeUnused(context.Background(), v); err != nil {
		t.Fatal(err)
	}
	cs.PrependReactor("list", "pods", func(ktesting.Action) (bool, runtime.Object, error) { return true, nil, errors.New("unavailable") })
	if err := c.VerifyVolumeUnused(context.Background(), v); err == nil {
		t.Fatal("unavailable cluster treated as detached")
	}
}

func TestNoPodsDoesNotEstablishControllerQuiescence(t *testing.T) {
	v, _, _, _ := volumeFixture()
	dep := volumeDeployment()
	dep.Generation = 2
	dep.Status.ObservedGeneration = 1
	controller := true
	one := int32(1)
	rs := &appsv1.ReplicaSet{ObjectMeta: metav1.ObjectMeta{Name: "old-rs", Namespace: "platform-apps", UID: "rs-uid", Generation: 1, OwnerReferences: []metav1.OwnerReference{{Kind: "Deployment", Name: dep.Name, UID: dep.UID, Controller: &controller}}}, Spec: appsv1.ReplicaSetSpec{Replicas: &one}}
	cs := fake.NewClientset(dep, rs)
	c := NewWithClientset(cs, "platform-apps")
	refused := func() {
		t.Helper()
		ctx, cancel := context.WithTimeout(context.Background(), 15*time.Millisecond)
		defer cancel()
		if err := c.QuiesceVolume(ctx, v.AppID, v); err == nil {
			t.Fatal("empty Pod list bypassed an active controller")
		}
	}
	refused()
	current, _ := cs.AppsV1().Deployments("platform-apps").Get(context.Background(), dep.Name, metav1.GetOptions{})
	current.Status.ObservedGeneration = current.Generation
	if _, err := cs.AppsV1().Deployments("platform-apps").UpdateStatus(context.Background(), current, metav1.UpdateOptions{}); err != nil {
		t.Fatal(err)
	}
	refused()
	rs.Spec.Replicas = new(int32)
	rs.Status.ObservedGeneration = rs.Generation
	if _, err := cs.AppsV1().ReplicaSets("platform-apps").Update(context.Background(), rs, metav1.UpdateOptions{}); err != nil {
		t.Fatal(err)
	}
	if err := c.QuiesceVolume(context.Background(), v.AppID, v); err != nil {
		t.Fatal(err)
	}
}
