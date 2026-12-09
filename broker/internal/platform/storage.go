package platform

import (
	"context"
	"strings"
	"time"
)

const ApplicationStorageClass = "local-path"

// StorageSpec is immutable for an application's lifetime. VolumeID is assigned
// by the server, never accepted as a claim name or host path from a client.
type StorageSpec struct {
	Size      string
	MountPath string
	VolumeID  string
}

// StorageIdentity is frozen before Helm or workload mutation. PV binding can
// happen later with WaitForFirstConsumer; its identity lives in the volume row.
type StorageIdentity struct {
	VolumeID  string
	Claim     string
	UID       string
	Class     string
	Size      string
	MountPath string
}

type Volume struct {
	ID, PVCName, PVCUID, PVName, PVUID       string
	StorageClass, RequestedSize, MountPath   string
	AppID, FormerAppID, CreationNonce, State string
	CreatedAt, ObservedAt                    time.Time
	Version                                  int64
	ApplicationHistory                       []string
	DeletionSubmitted                        bool
	DeletionMessage                          string
}

// VolumeLifecycleStore shares the acceptance database: attachment and deletion
// reservations cannot both win. Deletion never invents an application operation.
type VolumeLifecycleStore interface {
	VolumeStore
	ListVolumes(context.Context) ([]Volume, error)
	BeginVolumeDeletion(context.Context, string, int64, string, string, string) (Volume, error)
	MarkVolumeDeletionSubmitted(context.Context, string) error
	RecordVolumeDeletion(context.Context, string, string, string) error
}

type VolumeReclaimer interface {
	ObserveVolumeDeletion(context.Context, Volume) (ClaimObservation, error)
	ReclaimVolume(context.Context, Volume) (bool, error)
}

type ClaimObservation struct {
	PVCUID, PVName, PVUID, Phase string
}

func VolumeClaimName(id string) string { return "data-" + strings.ReplaceAll(id, "_", "-") }

func (v Volume) Identity() StorageIdentity {
	return StorageIdentity{VolumeID: v.ID, Claim: v.PVCName, UID: v.PVCUID,
		Class: v.StorageClass, Size: v.RequestedSize, MountPath: v.MountPath}
}

// VolumeStore is separate from Store so stateless adapters need no fake storage
// capability. Creation reservations are part of AcceptOperation's transaction.
type VolumeStore interface {
	GetVolume(context.Context, string) (Volume, error)
	GetApplicationVolume(context.Context, string) (Volume, bool, error)
	RecordVolumeObservation(context.Context, string, ClaimObservation) error
}

// VolumeCluster never exposes host files to the broker or mutates a PV.
type VolumeCluster interface {
	EnsureClaim(context.Context, Volume) (ClaimObservation, error)
	InspectClaim(context.Context, Volume) (ClaimObservation, error)
	QuiesceVolume(context.Context, string, Volume) error
	VerifyVolumeUnused(context.Context, Volume) error
}

// ApplicationStorage coordinates claim identity and consumers. BeforeApply and
// BeforeDelete may stop an owned workload; failures must retain its operation
// lock. VerifyDetached never deletes files, claims or volume metadata.
type ApplicationStorage interface {
	Prepare(context.Context, string, StorageSpec) (StorageIdentity, error)
	BeforeApply(context.Context, string, Revision) error
	VerifyTarget(context.Context, string, Revision) error
	BeforeDelete(context.Context, string) error
	VerifyDetached(context.Context, string) error
}
