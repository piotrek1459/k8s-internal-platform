package main

import (
	"bytes"
	"encoding/json"
	"os"
	"os/exec"
	"path/filepath"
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

func TestUnknownCommandCannotStartAPIOrOpenDatabase(t *testing.T) {
	if os.Getenv("PLATFORM_COMMAND_TEST") == "unknown" {
		os.Args = []string{"platform", "--unknown-upgrade-command"}
		main()
		return
	}
	path := filepath.Join(t.TempDir(), "must-not-open.db")
	command := exec.Command(os.Args[0], "-test.run=^TestUnknownCommandCannotStartAPIOrOpenDatabase$")
	command.Env = append(os.Environ(), "PLATFORM_COMMAND_TEST=unknown", "PLATFORM_DB="+path)
	output, err := command.CombinedOutput()
	if exit, ok := err.(*exec.ExitError); !ok || exit.ExitCode() != 2 {
		t.Fatalf("unexpected command outcome: %v", err)
	}
	if !strings.Contains(string(output), "unknown platform command") {
		t.Fatal("missing fixed command diagnostic")
	}
	if _, err := os.Stat(path); !os.IsNotExist(err) {
		t.Fatal("unknown command opened a database")
	}
}
