package volumes

import (
	"context"

	"k8s-internal-platform/broker/internal/platform"
	"log/slog"
	"time"
)

// ReconcileDeletion resumes the durable work record. It never removes the
// reservation on errors; explicit retry is required after a blocked outcome.
func (s *Service) ReconcileDeletion(ctx context.Context, id string) error {
	st, ok := s.Store.(platform.VolumeLifecycleStore)
	if !ok {
		return platform.Errorf(platform.CodeDependencyUnavailable, "volume lifecycle storage is unavailable")
	}
	cluster, ok := s.Cluster.(platform.VolumeReclaimer)
	if !ok {
		return platform.Errorf(platform.CodeDependencyUnavailable, "volume reclamation is unavailable")
	}
	v, err := st.GetVolume(ctx, id)
	if err != nil {
		return err
	}
	if v.State != "deleting" {
		return nil
	}
	failure := "Consumer absence could not be verified."
	step := func() error {
		if v.AppID != "" {
			return platform.Errorf(platform.CodeConflict, "volume is still attached")
		}
		if err := s.Cluster.VerifyVolumeUnused(ctx, v); err != nil {
			return err
		}
		failure = "Claim identity or the supported reclaim policy could not be verified."
		o, err := cluster.ObserveVolumeDeletion(ctx, v)
		if err != nil {
			return err
		}
		if o.PVCUID != "" {
			if err := st.RecordVolumeObservation(ctx, v.ID, o); err != nil {
				return err
			}
		}
		v, err = st.GetVolume(ctx, id)
		if err != nil {
			return err
		}
		if err := st.MarkVolumeDeletionSubmitted(ctx, id); err != nil {
			return err
		}
		v.DeletionSubmitted = true
		failure = "Guarded claim deletion or provisioner reclamation could not be verified."
		done, err := cluster.ReclaimVolume(ctx, v)
		if err != nil {
			return err
		}
		if done {
			return st.RecordVolumeDeletion(ctx, id, "deleted", "")
		}
		return st.RecordVolumeDeletion(ctx, id, "deleting", "Waiting for claim finalizers and local-path reclamation; data removal is not yet verified.")
	}
	if err := step(); err != nil {
		if ctx.Err() != nil {
			return ctx.Err()
		}
		if recordErr := st.RecordVolumeDeletion(ctx, id, "deletion_blocked", failure+" Resolve the storage conflict and retry deletion; the volume remains reserved."); recordErr != nil {
			return recordErr
		}
		return err
	}
	return nil
}

func (s *Service) RunDeletions(ctx context.Context, logger *slog.Logger) {
	st, ok := s.Store.(platform.VolumeLifecycleStore)
	if !ok {
		return
	}
	ticker := time.NewTicker(2 * time.Second)
	defer ticker.Stop()
	for {
		items, err := st.ListVolumes(ctx)
		if err == nil {
			for _, v := range items {
				if v.State != "deleting" {
					continue
				}
				step, cancel := context.WithTimeout(ctx, 20*time.Second)
				err := s.ReconcileDeletion(step, v.ID)
				cancel()
				if err != nil && ctx.Err() == nil {
					logger.Warn("volume_deletion_blocked", "volume_id", v.ID)
				}
			}
		}
		select {
		case <-ctx.Done():
			return
		case <-ticker.C:
		}
	}
}
