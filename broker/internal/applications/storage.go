package applications

import (
	"bytes"
	"encoding/json"
	"fmt"
	"path"
	"regexp"
	"strings"

	"k8s-internal-platform/broker/internal/platform"
	"k8s.io/apimachinery/pkg/api/resource"
)

type StorageInput struct {
	Size             string `json:"size,omitempty"`
	MountPath        string `json:"mountPath"`
	ExistingVolumeID string `json:"existingVolumeId,omitempty"`
}

func (in *StorageInput) UnmarshalJSON(raw []byte) error {
	type fields StorageInput
	var value fields
	decoder := json.NewDecoder(bytes.NewReader(raw))
	decoder.DisallowUnknownFields()
	if err := decoder.Decode(&value); err != nil {
		return err
	}
	var keys map[string]json.RawMessage
	if err := json.Unmarshal(raw, &keys); err != nil {
		return err
	}
	_, size := keys["size"]
	_, existing := keys["existingVolumeId"]
	if size && existing {
		return fmt.Errorf("storage must specify size or existingVolumeId, never both")
	}
	*in = StorageInput(value)
	return nil
}

func validateStorage(in *StorageInput, replicas int) (*platform.StorageSpec, error) {
	if in == nil {
		return nil, nil
	}
	if len(in.Size) > 32 {
		return nil, platform.FieldErrorf(platform.CodeInvalidInput, "storage.size", "storage quantity is too long")
	}
	if replicas > 1 {
		return nil, platform.FieldErrorf(platform.CodeInvalidInput, "replicas", "persistent applications support only zero or one replica")
	}
	if !ValidMountPath(in.MountPath) {
		return nil, platform.FieldErrorf(platform.CodeInvalidInput, "storage.mountPath", "a clean absolute non-system mount path such as /data is required")
	}
	if in.ExistingVolumeID != "" {
		if in.Size != "" || len(in.ExistingVolumeID) > 128 || !regexp.MustCompile(`^vol_[a-zA-Z0-9_-]+$`).MatchString(in.ExistingVolumeID) {
			return nil, platform.FieldErrorf(platform.CodeInvalidInput, "storage", "reuse requires a volume ID and mount path without a new size")
		}
		return &platform.StorageSpec{VolumeID: in.ExistingVolumeID, MountPath: in.MountPath}, nil
	}
	q, err := resource.ParseQuantity(in.Size)
	if err != nil || q.Sign() <= 0 {
		return nil, platform.FieldErrorf(platform.CodeInvalidInput, "storage.size", "a positive storage quantity such as 1Gi is required")
	}
	return &platform.StorageSpec{Size: q.String(), MountPath: in.MountPath}, nil
}

// ValidMountPath rejects ambiguous paths and OS/runtime/application-code mounts.
// The remaining writable path must still be configured by the application.
var mountCharacters = regexp.MustCompile(`^/[a-zA-Z0-9._/-]+$`)

func ValidMountPath(p string) bool {
	if !mountCharacters.MatchString(p) {
		return false
	}
	if len(p) > 255 || !strings.HasPrefix(p, "/") || p == "/" || path.Clean(p) != p || strings.ContainsAny(p, "\\\x00\r\n\t") {
		return false
	}
	for _, reserved := range []string{"/proc", "/sys", "/dev", "/tmp", "/run", "/var/run", "/etc", "/bin", "/sbin", "/usr", "/lib", "/lib64"} {
		if p == reserved || strings.HasPrefix(p, reserved+"/") {
			return false
		}
	}
	return true
}
