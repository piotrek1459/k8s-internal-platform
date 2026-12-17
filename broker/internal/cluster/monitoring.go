package cluster

import (
	"context"

	"k8s-internal-platform/broker/internal/metrics"
	metav1 "k8s.io/apimachinery/pkg/apis/meta/v1"
	"k8s.io/apimachinery/pkg/types"
)

// The opt-in Role permits one named ConfigMap read. The broker never receives
// the collector's Secret or any access to monitoring namespace logs.
func (c *Client) ScrapeDigest(ctx context.Context) (string, error) {
	config, err := c.cs.CoreV1().ConfigMaps("observability").Get(ctx, "prometheus", metav1.GetOptions{})
	if err != nil || config.Immutable == nil || !*config.Immutable || config.Labels["platform.local/installation-id"] == "" {
		return "", diagnosticUnavailable()
	}
	if c.networkIdentity != "" && config.Labels["platform.local/installation-id"] != c.networkIdentity {
		return "", diagnosticUnavailable()
	}
	return config.Data["scrape.sha256"], nil
}

// Keep collection cost bounded regardless of replica count. Reject incomplete
// inventories instead of presenting partial counts as healthy measurements.
func (c *Client) WorkloadTotals(ctx context.Context) (metrics.Workloads, error) {
	var totals metrics.Workloads
	opts := metav1.ListOptions{LabelSelector: appIDLabel, Limit: 500}
	deployments, err := c.cs.AppsV1().Deployments(c.namespace).List(ctx, opts)
	if err != nil || deployments.Continue != "" {
		return totals, diagnosticUnavailable()
	}
	owners := map[types.UID]string{}
	for _, d := range deployments.Items {
		app := d.Labels[appIDLabel]
		if app == "" || d.DeletionTimestamp != nil || !c.owned(d.ObjectMeta, app) || d.Spec.Replicas == nil {
			continue
		}
		owners[d.UID] = app
		totals.Desired += int64(*d.Spec.Replicas)
		totals.Ready += int64(d.Status.ReadyReplicas)
	}
	sets, err := c.cs.AppsV1().ReplicaSets(c.namespace).List(ctx, opts)
	if err != nil || sets.Continue != "" {
		return metrics.Workloads{}, diagnosticUnavailable()
	}
	setIDs := map[types.UID]string{}
	for _, set := range sets.Items {
		parent := metav1.GetControllerOf(&set)
		if parent != nil && parent.Kind == "Deployment" && set.UID != "" && owners[parent.UID] != "" && owners[parent.UID] == set.Labels[appIDLabel] {
			setIDs[set.UID] = owners[parent.UID]
		}
	}
	pods, err := c.cs.CoreV1().Pods(c.namespace).List(ctx, opts)
	if err != nil || pods.Continue != "" {
		return metrics.Workloads{}, diagnosticUnavailable()
	}
	for _, pod := range pods.Items {
		parent := metav1.GetControllerOf(&pod)
		if parent == nil || parent.Kind != "ReplicaSet" || pod.DeletionTimestamp != nil || setIDs[parent.UID] == "" || setIDs[parent.UID] != pod.Labels[appIDLabel] {
			continue
		}
		for _, container := range pod.Status.ContainerStatuses {
			totals.Restarts += int64(container.RestartCount)
		}
	}
	return totals, nil
}
