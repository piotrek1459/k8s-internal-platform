package cluster

import (
	"context"
	"encoding/json"
	"time"

	appsv1 "k8s.io/api/apps/v1"
	corev1 "k8s.io/api/core/v1"
	apierrors "k8s.io/apimachinery/pkg/api/errors"
	"k8s.io/apimachinery/pkg/api/resource"
	metav1 "k8s.io/apimachinery/pkg/apis/meta/v1"
	"k8s.io/apimachinery/pkg/types"

	"k8s-internal-platform/broker/internal/platform"
)

const volumeIDLabel = "platform.local/volume-id"
const volumeIntentAnnotation = "platform.local/creation-nonce"

var _ platform.VolumeCluster = (*Client)(nil)

func storageConflict(message string) error {
	return platform.Errorf(platform.CodeConflict, "%s", message)
}
func storageUnavailable() error {
	return platform.Errorf(platform.CodeDependencyUnavailable, "application storage could not be verified")
}

func (c *Client) EnsureClaim(ctx context.Context, v platform.Volume) (platform.ClaimObservation, error) {
	o, err := c.InspectClaim(ctx, v)
	if err != nil || o.PVCUID != "" {
		return o, err
	}
	if v.PVCUID != "" {
		return o, storageConflict("recorded volume is missing; automatic replacement is refused")
	}
	if v.CreationNonce == "" || v.PVCName != platform.VolumeClaimName(v.ID) || v.StorageClass != platform.ApplicationStorageClass {
		return o, storageConflict("volume creation intent is invalid")
	}
	size, err := resource.ParseQuantity(v.RequestedSize)
	if err != nil || size.Sign() <= 0 {
		return o, storageConflict("volume size is invalid")
	}
	class := v.StorageClass
	_, err = c.cs.CoreV1().PersistentVolumeClaims(c.namespace).Create(ctx, &corev1.PersistentVolumeClaim{
		ObjectMeta: metav1.ObjectMeta{Name: v.PVCName, Namespace: c.namespace,
			Labels:      map[string]string{volumeIDLabel: v.ID, "app.kubernetes.io/part-of": "k8s-internal-platform", "app.kubernetes.io/managed-by": "k8s-internal-platform"},
			Annotations: map[string]string{volumeIntentAnnotation: v.CreationNonce}},
		Spec: corev1.PersistentVolumeClaimSpec{StorageClassName: &class, AccessModes: []corev1.PersistentVolumeAccessMode{corev1.ReadWriteOnce},
			Resources: corev1.VolumeResourceRequirements{Requests: corev1.ResourceList{corev1.ResourceStorage: size}}},
	}, metav1.CreateOptions{})
	if err != nil && !apierrors.IsAlreadyExists(err) {
		return o, storageUnavailable()
	}
	return c.InspectClaim(ctx, v)
}

func (c *Client) InspectClaim(ctx context.Context, v platform.Volume) (platform.ClaimObservation, error) {
	return c.inspectClaim(ctx, v, false)
}

func (c *Client) inspectClaim(ctx context.Context, v platform.Volume, deleting bool) (platform.ClaimObservation, error) {
	var o platform.ClaimObservation
	if v.StorageClass != platform.ApplicationStorageClass {
		return o, storageConflict("volume storage class is unsupported")
	}
	sc, err := c.cs.StorageV1().StorageClasses().Get(ctx, v.StorageClass, metav1.GetOptions{})
	if err != nil {
		return o, storageUnavailable()
	}
	if sc.Provisioner != "rancher.io/local-path" {
		return o, storageConflict("volume provisioner differs from the supported local-path profile")
	}
	pvc, err := c.cs.CoreV1().PersistentVolumeClaims(c.namespace).Get(ctx, v.PVCName, metav1.GetOptions{})
	if apierrors.IsNotFound(err) && (v.PVCUID == "" || (deleting && v.DeletionSubmitted)) {
		return o, nil
	}
	if apierrors.IsNotFound(err) {
		return o, storageConflict("recorded volume is missing; automatic replacement is refused")
	}
	if err != nil {
		return o, storageUnavailable()
	}
	size, parseErr := resource.ParseQuantity(v.RequestedSize)
	request := pvc.Spec.Resources.Requests[corev1.ResourceStorage]
	if parseErr != nil || pvc.UID == "" || (!deleting && pvc.DeletionTimestamp != nil) ||
		(v.PVCUID != "" && string(pvc.UID) != v.PVCUID) || pvc.Labels[volumeIDLabel] != v.ID ||
		pvc.Labels["app.kubernetes.io/part-of"] != "k8s-internal-platform" ||
		pvc.Labels["app.kubernetes.io/managed-by"] != "k8s-internal-platform" ||
		pvc.Annotations[volumeIntentAnnotation] != v.CreationNonce || v.CreationNonce == "" ||
		len(pvc.OwnerReferences) != 0 || pvc.Spec.StorageClassName == nil || *pvc.Spec.StorageClassName != v.StorageClass ||
		len(pvc.Spec.AccessModes) != 1 || pvc.Spec.AccessModes[0] != corev1.ReadWriteOnce || request.Cmp(size) != 0 ||
		(pvc.Spec.VolumeMode != nil && *pvc.Spec.VolumeMode != corev1.PersistentVolumeFilesystem) ||
		pvc.Spec.DataSource != nil || pvc.Spec.DataSourceRef != nil || pvc.Spec.Selector != nil {
		return o, storageConflict("volume ownership, identity or configuration differs")
	}
	o = platform.ClaimObservation{PVCUID: string(pvc.UID), Phase: string(pvc.Status.Phase)}
	if pvc.Status.Phase == corev1.ClaimLost {
		return o, storageConflict("application volume binding was lost")
	}
	if pvc.Spec.VolumeName != "" {
		pv, err := c.cs.CoreV1().PersistentVolumes().Get(ctx, pvc.Spec.VolumeName, metav1.GetOptions{})
		if err != nil {
			return o, storageUnavailable()
		}
		ref := pv.Spec.ClaimRef
		if pv.UID == "" || (!deleting && pv.DeletionTimestamp != nil) || ref == nil || ref.Namespace != c.namespace || ref.Name != v.PVCName || ref.UID != pvc.UID ||
			pv.Spec.StorageClassName != v.StorageClass || (v.PVUID != "" && (v.PVUID != string(pv.UID) || v.PVName != pv.Name)) {
			return o, storageConflict("application volume binding identity differs")
		}
		if deleting && (pv.Spec.PersistentVolumeReclaimPolicy != corev1.PersistentVolumeReclaimDelete || pv.Annotations["pv.kubernetes.io/provisioned-by"] != "rancher.io/local-path") {
			return o, storageConflict("volume reclamation requires the supported local-path Delete policy")
		}
		o.PVName = pv.Name
		o.PVUID = string(pv.UID)
	} else if v.PVUID != "" || pvc.Status.Phase == corev1.ClaimBound {
		return o, storageConflict("recorded volume binding is missing")
	}
	return o, nil
}

func usesClaim(pod corev1.Pod, claim string) bool {
	for _, v := range pod.Spec.Volumes {
		if v.PersistentVolumeClaim != nil && v.PersistentVolumeClaim.ClaimName == claim {
			return true
		}
	}
	return false
}

// A label alone cannot authorize draining another workload. Follow the actual
// Pod -> ReplicaSet -> owned Deployment UID chain before scaling anything.
func (c *Client) volumeConsumers(ctx context.Context, v platform.Volume, appID string, deployment *appsv1.Deployment) (bool, error) {
	pods, err := c.cs.CoreV1().Pods(c.namespace).List(ctx, metav1.ListOptions{})
	if err != nil {
		return false, storageUnavailable()
	}
	consumers := false
	for _, pod := range pods.Items {
		if !usesClaim(pod, v.PVCName) {
			continue
		}
		consumers = true
		if deployment == nil || appID == "" || pod.Labels[appIDLabel] != appID {
			return true, storageConflict("volume has an unverified consumer")
		}
		owner := metav1.GetControllerOf(&pod)
		if owner == nil || owner.Kind != "ReplicaSet" || owner.UID == "" {
			return true, storageConflict("volume consumer ownership is unverified")
		}
		rs, err := c.cs.AppsV1().ReplicaSets(c.namespace).Get(ctx, owner.Name, metav1.GetOptions{})
		if err != nil {
			return true, storageUnavailable()
		}
		parent := metav1.GetControllerOf(rs)
		if rs.UID != owner.UID || parent == nil || parent.Kind != "Deployment" || parent.UID != deployment.UID || parent.Name != deployment.Name {
			return true, storageConflict("volume consumer ownership differs")
		}
	}
	return consumers, nil
}

func (c *Client) QuiesceVolume(ctx context.Context, appID string, v platform.Volume) error {
	ctx, cancel := context.WithTimeout(ctx, 90*time.Second)
	defer cancel()
	dep, err := c.cs.AppsV1().Deployments(c.namespace).Get(ctx, releaseFor(appID), metav1.GetOptions{})
	if apierrors.IsNotFound(err) {
		dep = nil
	} else if err != nil {
		return storageUnavailable()
	}
	if dep != nil && (!c.owned(dep.ObjectMeta, appID) || dep.UID == "" || dep.ResourceVersion == "") {
		return storageConflict("application deployment ownership is unverified")
	}
	if _, err := c.volumeConsumers(ctx, v, appID, dep); err != nil {
		return err
	}
	// An idle foreign controller can create a writer after a Pod-only scan.
	// Permit only this verified Deployment and its actual ReplicaSet children.
	if err := c.verifyVolumeControllers(ctx, v, dep); err != nil {
		return err
	}
	if dep != nil {
		patch, _ := json.Marshal([]map[string]any{
			{"op": "test", "path": "/metadata/uid", "value": string(dep.UID)},
			{"op": "test", "path": "/metadata/resourceVersion", "value": dep.ResourceVersion},
			{"op": "add", "path": "/spec/replicas", "value": 0},
		})
		if _, err := c.cs.AppsV1().Deployments(c.namespace).Patch(ctx, dep.Name, types.JSONPatchType, patch, metav1.PatchOptions{}); err != nil {
			return storageConflict("deployment changed; storage quiescence remains unverified")
		}
	}
	ticker := time.NewTicker(200 * time.Millisecond)
	defer ticker.Stop()
	for {
		busy, err := c.volumeConsumers(ctx, v, appID, dep)
		if err != nil {
			return err
		}
		if !busy {
			stopped, err := c.volumeControllersStopped(ctx, dep)
			if err != nil {
				return err
			}
			if stopped {
				return nil
			}
		}
		select {
		case <-ctx.Done():
			return storageConflict("previous storage consumers have not stopped")
		case <-ticker.C:
		}
	}
}

// Absence of Pods is insufficient while an old ReplicaSet can still create a
// consumer. Wait for observed zero intent as well as actual consumer absence.
func (c *Client) volumeControllersStopped(ctx context.Context, dep *appsv1.Deployment) (bool, error) {
	if dep == nil {
		return true, nil
	}
	current, err := c.cs.AppsV1().Deployments(c.namespace).Get(ctx, dep.Name, metav1.GetOptions{})
	if err != nil {
		return false, storageUnavailable()
	}
	if current.UID != dep.UID || current.DeletionTimestamp != nil || current.Spec.Replicas == nil || *current.Spec.Replicas != 0 {
		return false, storageConflict("deployment changed during storage quiescence")
	}
	if current.Status.ObservedGeneration < current.Generation {
		return false, nil
	}
	sets, err := c.cs.AppsV1().ReplicaSets(c.namespace).List(ctx, metav1.ListOptions{})
	if err != nil {
		return false, storageUnavailable()
	}
	for _, rs := range sets.Items {
		owner := metav1.GetControllerOf(&rs)
		if owner == nil || owner.Kind != "Deployment" || owner.UID != dep.UID {
			continue
		}
		if rs.Spec.Replicas == nil || *rs.Spec.Replicas != 0 || rs.Status.ObservedGeneration < rs.Generation || rs.Status.Replicas != 0 {
			return false, nil
		}
	}
	return true, nil
}

func (c *Client) VerifyVolumeUnused(ctx context.Context, v platform.Volume) error {
	busy, err := c.volumeConsumers(ctx, v, "", nil)
	if err != nil {
		return err
	}
	if busy {
		return storageConflict("volume still has consumers")
	}
	return c.verifyNoVolumeControllers(ctx, v)
}
