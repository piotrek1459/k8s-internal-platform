package platform

import "context"

// NetworkPolicy is an optimistic-concurrency protected installation policy.
// Its version is the resourceVersion of the single installer-owned ConfigMap.
type NetworkPolicy struct {
	Version          string   `json:"version"`
	ManagementCIDRs  []string `json:"managementCIDRs"`
	ApplicationCIDRs []string `json:"applicationCIDRs"`
}

type NetworkSnapshot struct {
	Policy NetworkPolicy  `json:"policy"`
	Status map[string]any `json:"status"`
}

type NetworkControl interface {
	ReadNetwork(context.Context) (NetworkSnapshot, error)
	UpdateNetwork(context.Context, NetworkPolicy) (NetworkPolicy, error)
}
