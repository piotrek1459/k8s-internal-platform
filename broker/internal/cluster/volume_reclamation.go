package cluster

import (
	"context"

	"k8s-internal-platform/broker/internal/platform"

	appsv1 "k8s.io/api/apps/v1"
	corev1 "k8s.io/api/core/v1"
	apierrors "k8s.io/apimachinery/pkg/api/errors"
	metav1 "k8s.io/apimachinery/pkg/apis/meta/v1"
	"k8s.io/apimachinery/pkg/types"
)

var _ platform.VolumeReclaimer = (*Client)(nil)

// Detached means no Pod or controller template can recreate a consumer, even
// when replicas are zero. Only reads in the managed namespace are required.
func (c *Client) verifyNoVolumeControllers(ctx context.Context, v platform.Volume) error {
	return c.verifyVolumeControllers(ctx, v, nil)
}

func (c *Client) verifyVolumeControllers(ctx context.Context, v platform.Volume, allowed *appsv1.Deployment) error {
	uses := func(s corev1.PodSpec) bool { return usesClaim(corev1.Pod{Spec: s}, v.PVCName) }
	deployments, err := c.cs.AppsV1().Deployments(c.namespace).List(ctx, metav1.ListOptions{})
	if err != nil {
		return storageUnavailable()
	}
	for _, x := range deployments.Items {
		if allowed != nil && x.UID == allowed.UID && x.Name == allowed.Name {
			continue
		}
		if uses(x.Spec.Template.Spec) {
			return storageConflict("volume still has a deployment reference")
		}
	}
	sets, err := c.cs.AppsV1().ReplicaSets(c.namespace).List(ctx, metav1.ListOptions{})
	if err != nil {
		return storageUnavailable()
	}
	for _, x := range sets.Items {
		owner := metav1.GetControllerOf(&x)
		if allowed != nil && owner != nil && owner.Kind == "Deployment" && owner.UID == allowed.UID && owner.Name == allowed.Name {
			continue
		}
		if uses(x.Spec.Template.Spec) {
			return storageConflict("volume still has a ReplicaSet reference")
		}
	}
	stateful, err := c.cs.AppsV1().StatefulSets(c.namespace).List(ctx, metav1.ListOptions{})
	if err != nil {
		return storageUnavailable()
	}
	for _, x := range stateful.Items {
		if uses(x.Spec.Template.Spec) {
			return storageConflict("volume still has a StatefulSet reference")
		}
	}
	daemons, err := c.cs.AppsV1().DaemonSets(c.namespace).List(ctx, metav1.ListOptions{})
	if err != nil {
		return storageUnavailable()
	}
	for _, x := range daemons.Items {
		if uses(x.Spec.Template.Spec) {
			return storageConflict("volume still has a DaemonSet reference")
		}
	}
	jobs, err := c.cs.BatchV1().Jobs(c.namespace).List(ctx, metav1.ListOptions{})
	if err != nil {
		return storageUnavailable()
	}
	for _, x := range jobs.Items {
		if uses(x.Spec.Template.Spec) {
			return storageConflict("volume still has a Job reference")
		}
	}
	cron, err := c.cs.BatchV1().CronJobs(c.namespace).List(ctx, metav1.ListOptions{})
	if err != nil {
		return storageUnavailable()
	}
	for _, x := range cron.Items {
		if uses(x.Spec.JobTemplate.Spec.Template.Spec) {
			return storageConflict("volume still has a CronJob reference")
		}
	}
	return nil
}

func (c *Client) ObserveVolumeDeletion(ctx context.Context, v platform.Volume) (platform.ClaimObservation, error) {
	return c.inspectClaim(ctx, v, true)
}

// Successful DELETE is not completion. PVC finalizers and asynchronous provisioner
// cleanup must finish; a same-named replacement is never deleted or adopted.
func (c *Client) ReclaimVolume(ctx context.Context, v platform.Volume) (bool, error) {
	if !v.DeletionSubmitted {
		return false, storageConflict("volume deletion was not durably reserved")
	}
	if err := c.VerifyVolumeUnused(ctx, v); err != nil {
		return false, err
	}
	pvc, err := c.cs.CoreV1().PersistentVolumeClaims(c.namespace).Get(ctx, v.PVCName, metav1.GetOptions{})
	if err != nil && !apierrors.IsNotFound(err) {
		return false, storageUnavailable()
	}
	if err == nil {
		o, err := c.inspectClaim(ctx, v, true)
		if err != nil {
			return false, err
		}
		if v.PVCUID == "" || o.PVCUID != v.PVCUID || o.PVName != v.PVName || o.PVUID != v.PVUID || pvc.ResourceVersion == "" {
			return false, storageConflict("volume deletion identity changed")
		}
		if pvc.DeletionTimestamp == nil {
			uid := types.UID(v.PVCUID)
			rv := pvc.ResourceVersion
			if err := c.cs.CoreV1().PersistentVolumeClaims(c.namespace).Delete(ctx, v.PVCName, metav1.DeleteOptions{Preconditions: &metav1.Preconditions{UID: &uid, ResourceVersion: &rv}}); err != nil && !apierrors.IsNotFound(err) {
				return false, storageConflict("claim changed before guarded deletion; retry verification")
			}
		}
		return false, nil
	}
	if v.PVName != "" {
		pv, err := c.cs.CoreV1().PersistentVolumes().Get(ctx, v.PVName, metav1.GetOptions{})
		if apierrors.IsNotFound(err) {
			return true, nil
		}
		if err != nil {
			return false, storageUnavailable()
		}
		if string(pv.UID) != v.PVUID {
			return false, storageConflict("recorded PV was replaced; automatic reclamation is refused")
		}
		if pv.Spec.PersistentVolumeReclaimPolicy != corev1.PersistentVolumeReclaimDelete || pv.Annotations["pv.kubernetes.io/provisioned-by"] != "rancher.io/local-path" {
			return false, storageConflict("volume reclaim policy or provisioner changed")
		}
		return false, nil
	}
	return true, nil
}
