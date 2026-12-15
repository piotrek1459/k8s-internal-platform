package main

import (
	"encoding/json"
	"io"
	"strings"

	"k8s-internal-platform/broker/internal/helm"
	"k8s-internal-platform/broker/internal/platform"
)

// Reuse the execution adapter's chart identity calculation. This command never
// opens SQLite, configures authentication, starts a worker or contacts Kubernetes.
func writeUpgradeContract(out io.Writer) error {
	a, err := helm.NewAdapter("platform-apps", nil)
	if err != nil {
		return err
	}
	frozen, err := a.PrepareExecution("upgrade_check", platform.Revision{
		Spec:   platform.RevisionSpec{Profile: platform.ProfileHTTP, ContainerPort: 8080, Replicas: 0},
		Frozen: &platform.FrozenSpec{ImageDigest: "platform.local/contract@sha256:" + strings.Repeat("0", 64)},
	})
	if err != nil {
		return err
	}
	return json.NewEncoder(out).Encode(map[string]any{
		"formatVersion": 1, "version": buildVersion,
		"chartVersion": frozen.ChartVersion, "chartArtifactDigest": frozen.ChartArtifactDigest,
	})
}
