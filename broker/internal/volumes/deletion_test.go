package volumes

import (
	"context"
	"errors"

	"k8s-internal-platform/broker/internal/applications"
	"k8s-internal-platform/broker/internal/platform"
	"k8s-internal-platform/broker/internal/store"
	"testing"
)

type reclaimFixture struct {
	observation platform.ClaimObservation
	done, busy  bool
	failure     error
	calls       int
	submitted   bool
}

func (c *reclaimFixture) EnsureClaim(context.Context, platform.Volume) (platform.ClaimObservation, error) {
	panic("deletion must never provision storage")
}
func (c *reclaimFixture) InspectClaim(context.Context, platform.Volume) (platform.ClaimObservation, error) {
	return c.observation, nil
}
func (c *reclaimFixture) QuiesceVolume(context.Context, string, platform.Volume) error {
	panic("detached deletion must not stop another app")
}
func (c *reclaimFixture) VerifyVolumeUnused(context.Context, platform.Volume) error {
	if c.busy {
		return errors.New("foreign consumer")
	}
	return nil
}
func (c *reclaimFixture) ObserveVolumeDeletion(context.Context, platform.Volume) (platform.ClaimObservation, error) {
	return c.observation, c.failure
}
func (c *reclaimFixture) ReclaimVolume(_ context.Context, v platform.Volume) (bool, error) {
	c.calls++
	c.submitted = v.DeletionSubmitted
	return c.done, c.failure
}

func TestDeletionCheckpointSurvivesProcessReplacementAndDoesNotReleaseOnFailure(t *testing.T) {
	ctx := context.Background()
	path := t.TempDir() + "/metadata.db"
	db, err := store.Open(ctx, path)
	if err != nil {
		t.Fatal(err)
	}
	st := store.New(db)
	factory := applications.Factory{IDs: platform.RandomIDGenerator{}, Clock: platform.SystemClock{}}
	req := factory.NewCreateRequest("original", platform.RevisionSpec{Replicas: 1, Storage: &platform.StorageSpec{Size: "1Gi", MountPath: "/data"}}, "key", "hash", "admin", "")
	if _, err := st.AcceptOperation(ctx, req); err != nil {
		t.Fatal(err)
	}
	observation := platform.ClaimObservation{PVCUID: "claim-original", PVName: "pv-original", PVUID: "pv-uid", Phase: "Bound"}
	if err := st.RecordVolumeObservation(ctx, req.Volume.ID, observation); err != nil {
		t.Fatal(err)
	}
	if err := st.TransitionOperation(ctx, req.Op.ID, platform.OperationSucceeded, "done", ""); err != nil {
		t.Fatal(err)
	}
	app, _, err := st.GetApplicationWithRevision(ctx, req.Application.ID)
	if err != nil {
		t.Fatal(err)
	}
	del := factory.NewDeleteRequest(app, app.Version, "delete", "delete-hash", "admin", "")
	if _, err := st.AcceptOperation(ctx, del); err != nil {
		t.Fatal(err)
	}
	if err := st.TransitionDeleteOperation(ctx, del.Op.ID); err != nil {
		t.Fatal(err)
	}
	v, err := st.GetVolume(ctx, req.Volume.ID)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := st.BeginVolumeDeletion(ctx, v.ID, v.Version, v.ID, "admin", ""); err != nil {
		t.Fatal(err)
	}
	cluster := &reclaimFixture{observation: observation}
	svc := &Service{Store: st, Cluster: cluster}
	if err := svc.ReconcileDeletion(ctx, v.ID); err != nil || !cluster.submitted {
		t.Fatalf("checkpoint not persisted before mutation: %v", err)
	}
	db.Close()
	db, err = store.Open(ctx, path)
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	st = store.New(db)
	svc.Store = st
	pending, err := st.GetVolume(ctx, v.ID)
	if err != nil || !pending.DeletionSubmitted || pending.State != "deleting" {
		t.Fatal("process replacement lost durable intent")
	}
	cluster.busy = true
	if err := svc.ReconcileDeletion(ctx, v.ID); err == nil {
		t.Fatal("foreign consumer was not blocked")
	}
	blocked, _ := st.GetVolume(ctx, v.ID)
	if blocked.State != "deletion_blocked" || blocked.AppID != "" {
		t.Fatal("failed deletion released its reservation")
	}
	if _, err := st.BeginVolumeDeletion(ctx, v.ID, blocked.Version, v.ID, "admin", ""); err != nil {
		t.Fatal(err)
	}
	cluster.busy = false
	cluster.done = true
	if err := svc.ReconcileDeletion(ctx, v.ID); err != nil {
		t.Fatal(err)
	}
	final, _ := st.GetVolume(ctx, v.ID)
	if final.State != "deleted" || final.PVCUID != observation.PVCUID || len(final.ApplicationHistory) != 1 {
		t.Fatal("deletion lost identity/history tombstone")
	}
}
