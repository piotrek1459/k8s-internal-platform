// Package volumes coordinates durable storage identity with namespaced claims.
// It never reads application files or grants the broker host/PV write access.
package volumes

import (
	"context"

	"k8s-internal-platform/broker/internal/platform"
)

type Service struct {
	Store   platform.VolumeStore
	Cluster platform.VolumeCluster
}

var _ platform.ApplicationStorage = (*Service)(nil)

func (s *Service) owned(ctx context.Context, appID string, spec platform.StorageSpec) (platform.Volume, error) {
	v, err := s.Store.GetVolume(ctx, spec.VolumeID)
	if err != nil {
		return v, err
	}
	if v.AppID != appID || v.RequestedSize != spec.Size || v.MountPath != spec.MountPath || v.StorageClass != platform.ApplicationStorageClass {
		return v, platform.Errorf(platform.CodeConflict, "volume association or storage specification differs")
	}
	return v, nil
}

func (s *Service) Prepare(ctx context.Context, appID string, spec platform.StorageSpec) (platform.StorageIdentity, error) {
	v, err := s.owned(ctx, appID, spec)
	if err != nil {
		return platform.StorageIdentity{}, err
	}
	o, err := s.Cluster.EnsureClaim(ctx, v)
	if err != nil {
		return platform.StorageIdentity{}, err
	}
	if err := s.Store.RecordVolumeObservation(ctx, v.ID, o); err != nil {
		return platform.StorageIdentity{}, err
	}
	v, err = s.Store.GetVolume(ctx, v.ID)
	return v.Identity(), err
}

func (s *Service) snapshot(ctx context.Context, appID string, rev platform.Revision) (platform.Volume, error) {
	if rev.Spec.Storage == nil || rev.Frozen == nil || rev.Frozen.Storage == nil {
		return platform.Volume{}, platform.Errorf(platform.CodeConflict, "persistent execution has no frozen storage identity")
	}
	v, err := s.owned(ctx, appID, *rev.Spec.Storage)
	if err != nil {
		return v, err
	}
	if v.PVCUID == "" || v.Identity() != *rev.Frozen.Storage {
		return v, platform.Errorf(platform.CodeConflict, "frozen volume identity differs; storage remains blocked")
	}
	return v, nil
}

func (s *Service) inspect(ctx context.Context, v platform.Volume, requireBound bool) error {
	o, err := s.Cluster.InspectClaim(ctx, v)
	if err != nil {
		return err
	}
	if o.PVCUID == "" {
		return platform.Errorf(platform.CodeConflict, "recorded application volume is missing")
	}
	if requireBound && o.Phase != "Bound" {
		return platform.Errorf(platform.CodeConflict, "application volume is not bound")
	}
	return s.Store.RecordVolumeObservation(ctx, v.ID, o)
}

func (s *Service) BeforeApply(ctx context.Context, appID string, rev platform.Revision) error {
	v, err := s.snapshot(ctx, appID, rev)
	if err != nil {
		return err
	}
	if err := s.inspect(ctx, v, false); err != nil {
		return err
	}
	return s.Cluster.QuiesceVolume(ctx, appID, v)
}

func (s *Service) VerifyTarget(ctx context.Context, appID string, rev platform.Revision) error {
	v, err := s.snapshot(ctx, appID, rev)
	if err != nil {
		return err
	}
	return s.inspect(ctx, v, rev.Spec.Replicas > 0)
}

func (s *Service) BeforeDelete(ctx context.Context, appID string) error {
	v, found, err := s.Store.GetApplicationVolume(ctx, appID)
	if err != nil || !found {
		return err
	}
	if v.AppID != appID {
		return platform.Errorf(platform.CodeConflict, "volume is not attached to this application")
	}
	o, err := s.Cluster.InspectClaim(ctx, v)
	if err != nil {
		return err
	}
	// An initial deployment may have failed before it created any PVC. Deletion
	// still retains the reservation and does not create storage as a side effect.
	if o.PVCUID != "" {
		if err := s.Store.RecordVolumeObservation(ctx, v.ID, o); err != nil {
			return err
		}
	}
	return s.Cluster.QuiesceVolume(ctx, appID, v)
}

func (s *Service) VerifyDetached(ctx context.Context, appID string) error {
	v, found, err := s.Store.GetApplicationVolume(ctx, appID)
	if err != nil || !found {
		return err
	}
	if _, err := s.Cluster.InspectClaim(ctx, v); err != nil {
		return err
	}
	return s.Cluster.VerifyVolumeUnused(ctx, v)
}
