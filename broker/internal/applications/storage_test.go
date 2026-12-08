package applications

import (
	"testing"

	"k8s-internal-platform/broker/internal/platform"
)

func TestPersistentCreateValidation(t *testing.T) {
	base := CreateInput{Name: "notes", Image: "example/notes:v1", ContainerPort: 8080, Profile: "http", Exposure: platform.Exposure{Mode: platform.ExposureInternal}}
	for _, p := range []string{"/", "/data/../etc", "/data/", "//data", "/proc/a", "/dev/x", "/var/run/secrets/x", "/tmp", "/etc/a", "/data\n"} {
		t.Run(p, func(t *testing.T) {
			in := base
			in.Storage = &StorageInput{Size: "1Gi", MountPath: p}
			if _, err := ValidateCreate(in); err == nil {
				t.Fatal("unsafe mount accepted")
			}
		})
	}
	for _, size := range []string{"", "0", "-1Gi", "oops"} {
		in := base
		in.Storage = &StorageInput{Size: size, MountPath: "/data"}
		if _, err := ValidateCreate(in); err == nil {
			t.Fatalf("invalid size %q accepted", size)
		}
	}
	in := base
	in.Storage = &StorageInput{Size: "1Gi", MountPath: "/data"}
	for _, count := range []int{0, 1, 2} {
		in.Replicas = &count
		spec, err := ValidateCreate(in)
		if count == 2 {
			if err == nil {
				t.Fatal("multiple writers accepted")
			}
			continue
		}
		if err != nil || spec.Storage == nil || spec.Storage.MountPath != "/data" {
			t.Fatalf("valid persistent create: %+v %v", spec, err)
		}
	}
	in.Replicas = nil
	in.Storage.ExistingVolumeID = "vol_existing"
	if _, err := ValidateCreate(in); err == nil {
		t.Fatal("unimplemented reuse accepted")
	}
	if _, err := ValidateCreate(base); err != nil {
		t.Fatalf("stateless compatibility: %v", err)
	}
}

func TestPersistentUpdateRejectsScaleButRetainsIdentity(t *testing.T) {
	spec := platform.RevisionSpec{Replicas: 1, Storage: &platform.StorageSpec{Size: "1Gi", MountPath: "/data", VolumeID: "vol_one"}}
	for _, count := range []int{0, 1, 2} {
		next, err := ValidateUpdate(spec, UpdateInput{Replicas: &count})
		if count == 2 {
			if err == nil {
				t.Fatal("unsafe scale accepted")
			}
		} else if err != nil || *next.Storage != *spec.Storage {
			t.Fatalf("storage changed: %+v %v", next, err)
		}
	}
}
