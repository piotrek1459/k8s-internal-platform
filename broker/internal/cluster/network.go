package cluster

import (
	"context"
	"encoding/json"
	"k8s-internal-platform/broker/internal/platform"
	apierrors "k8s.io/apimachinery/pkg/api/errors"
	metav1 "k8s.io/apimachinery/pkg/apis/meta/v1"
)

const networkNamespace = "platform-system"

// WithNetworkIdentity confines network writes/observations to this installation.
// Ordinary application adapters keep their namespace-scoped behavior unchanged.
func (c *Client) WithNetworkIdentity(identity string) *Client {
	c.networkIdentity = identity
	return c
}
func (c *Client) ownsNetwork(labels map[string]string) bool {
	return c.networkIdentity != "" && labels["app.kubernetes.io/part-of"] == "k8s-internal-platform" && labels["platform.local/installation-id"] == c.networkIdentity
}

func (c *Client) ReadNetwork(ctx context.Context) (platform.NetworkSnapshot, error) {
	var result platform.NetworkSnapshot
	policy, err := c.cs.CoreV1().ConfigMaps(networkNamespace).Get(ctx, "platform-home-access", metav1.GetOptions{})
	if err != nil {
		return result, platform.Errorf(platform.CodeDependencyUnavailable, "network policy is unavailable")
	}
	if !c.ownsNetwork(policy.Labels) || policy.DeletionTimestamp != nil {
		return result, platform.Errorf(platform.CodeConflict, "network policy ownership differs")
	}
	if err := json.Unmarshal([]byte(policy.Data["policy.json"]), &result.Policy); err != nil {
		return result, platform.Errorf(platform.CodeDependencyUnavailable, "network policy is invalid")
	}
	result.Policy.Version = policy.ResourceVersion
	result.Status = map[string]any{"state": "pending"}
	status, err := c.cs.CoreV1().ConfigMaps(networkNamespace).Get(ctx, "platform-home-status", metav1.GetOptions{})
	if err == nil && c.ownsNetwork(status.Labels) && status.DeletionTimestamp == nil {
		var state map[string]any
		if json.Unmarshal([]byte(status.Data["status.json"]), &state) == nil {
			result.Status = state
		}
	}
	return result, nil
}

func (c *Client) UpdateNetwork(ctx context.Context, policy platform.NetworkPolicy) (platform.NetworkPolicy, error) {
	current, err := c.cs.CoreV1().ConfigMaps(networkNamespace).Get(ctx, "platform-home-access", metav1.GetOptions{})
	if err != nil {
		return policy, platform.Errorf(platform.CodeDependencyUnavailable, "network policy is unavailable")
	}
	if !c.ownsNetwork(current.Labels) || current.DeletionTimestamp != nil {
		return policy, platform.Errorf(platform.CodeConflict, "network policy ownership differs")
	}
	if current.ResourceVersion != policy.Version {
		return policy, platform.Errorf(platform.CodeVersionConflict, "network policy changed; reload settings")
	}
	raw, err := json.Marshal(struct {
		ManagementCIDRs  []string `json:"managementCIDRs"`
		ApplicationCIDRs []string `json:"applicationCIDRs"`
	}{policy.ManagementCIDRs, policy.ApplicationCIDRs})
	if err != nil {
		return policy, err
	}
	if current.Data == nil {
		current.Data = map[string]string{}
	}
	current.Data["policy.json"] = string(raw)
	updated, err := c.cs.CoreV1().ConfigMaps(networkNamespace).Update(ctx, current, metav1.UpdateOptions{})
	if apierrors.IsConflict(err) {
		return policy, platform.Errorf(platform.CodeVersionConflict, "network policy changed; reload settings")
	}
	if err != nil {
		return policy, platform.Errorf(platform.CodeDependencyUnavailable, "network policy update failed")
	}
	policy.Version = updated.ResourceVersion
	return policy, nil
}
