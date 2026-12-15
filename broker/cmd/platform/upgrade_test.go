package main

import (
	"bytes"
	"encoding/json"
	"strings"
	"testing"
)

func TestUpgradeContractDoesNotRequireDatabaseOrCluster(t *testing.T) {
	t.Setenv("PLATFORM_DB", "/unavailable/database")
	var output bytes.Buffer
	if err := writeUpgradeContract(&output); err != nil {
		t.Fatal(err)
	}
	var value map[string]any
	if err := json.Unmarshal(output.Bytes(), &value); err != nil {
		t.Fatal(err)
	}
	if value["version"] != buildVersion || value["formatVersion"] != float64(1) || value["chartVersion"] == "" {
		t.Fatalf("incomplete contract: %v", value)
	}
	digest, _ := value["chartArtifactDigest"].(string)
	if len(digest) != 71 || !strings.HasPrefix(digest, "sha256:") {
		t.Fatal("invalid chart identity")
	}
}
