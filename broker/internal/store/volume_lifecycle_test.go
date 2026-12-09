package store

import (
	"context"

	"k8s-internal-platform/broker/internal/platform"
	"sync"
	"testing"
)

func retainedFixture(t *testing.T, s *Store) platform.Volume {
	t.Helper()
	ctx := context.Background()
	r := storageAccept("original")
	if _, err := s.AcceptOperation(ctx, r); err != nil {
		t.Fatal(err)
	}
	if err := s.RecordVolumeObservation(ctx, r.Volume.ID, platform.ClaimObservation{PVCUID: "claim-original", PVName: "pv-original", PVUID: "pv-original-uid", Phase: "Bound"}); err != nil {
		t.Fatal(err)
	}
	if err := s.TransitionOperation(ctx, r.Op.ID, platform.OperationSucceeded, "done", ""); err != nil {
		t.Fatal(err)
	}
	detachFixture(t, s, r.Application.ID)
	v, err := s.GetVolume(ctx, r.Volume.ID)
	if err != nil {
		t.Fatal(err)
	}
	return v
}

func detachFixture(t *testing.T, s *Store, id string) {
	t.Helper()
	ctx := context.Background()
	app, err := s.GetApplication(ctx, id)
	if err != nil {
		t.Fatal(err)
	}
	r := platform.AcceptRequest{Type: platform.OperationDelete, Application: app, ExpectVersion: app.Version,
		Revision: platform.Revision{ID: "delete-rev-" + id, AppID: id, Number: 2}, Op: platform.Operation{ID: "delete-op-" + id, AppID: id, Type: platform.OperationDelete, TargetRevision: "delete-rev-" + id}}
	if _, err := s.AcceptOperation(ctx, r); err != nil {
		t.Fatal(err)
	}
	if err := s.TransitionDeleteOperation(ctx, r.Op.ID); err != nil {
		t.Fatal(err)
	}
}

func reuseFixture(id string, v platform.Volume) platform.AcceptRequest {
	r := storageAccept(id)
	r.Volume = nil
	r.Revision.Spec.Storage = &platform.StorageSpec{VolumeID: v.ID, MountPath: v.MountPath}
	return r
}

func TestRetainedReuseIsExclusiveAndPreservesHistory(t *testing.T) {
	ctx := context.Background()
	s := newStore(t)
	v := retainedFixture(t, s)
	r := reuseFixture("reuse", v)
	first, err := s.AcceptOperation(ctx, r)
	if err != nil {
		t.Fatal(err)
	}
	rev, err := s.GetRevision(ctx, r.Revision.ID)
	if err != nil || rev.Spec.Storage.Size != v.RequestedSize {
		t.Fatalf("immutable size not resolved: %+v %v", rev, err)
	}
	retry := reuseFixture("retry", v)
	retry.IdempotencyKey = r.IdempotencyKey
	retry.RequestHash = r.RequestHash
	replay, err := s.AcceptOperation(ctx, retry)
	if err != nil || !replay.Deduplicated || replay.OperationID != first.OperationID {
		t.Fatalf("lost response replay: %+v %v", replay, err)
	}
	if _, err := s.AcceptOperation(ctx, reuseFixture("contender", v)); err == nil {
		t.Fatal("volume attached twice")
	}
	if _, err := s.GetApplication(ctx, "contender"); err == nil {
		t.Fatal("failed reservation leaked an app")
	}
	now, _ := s.GetVolume(ctx, v.ID)
	if now.PVCUID != v.PVCUID || now.PVUID != v.PVUID || now.AppID != "reuse" || len(now.ApplicationHistory) != 2 {
		t.Fatalf("identity/history changed: %+v", now)
	}
	old, found, err := s.GetApplicationVolume(ctx, "original")
	if err != nil || !found || old.ID != v.ID {
		t.Fatal("old app history was lost")
	}
	if _, err := s.BeginVolumeDeletion(ctx, v.ID, now.Version, v.ID, "admin", ""); err == nil {
		t.Fatal("associated volume deletion accepted")
	}
}

func TestReuseRejectsIncompatibleAndUncreatedVolumes(t *testing.T) {
	for _, kind := range []string{"mount", "size", "class", "missing-claim", "stopped"} {
		t.Run(kind, func(t *testing.T) {
			ctx := context.Background()
			s := newStore(t)
			v := retainedFixture(t, s)
			r := reuseFixture("reuse", v)
			switch kind {
			case "mount":
				r.Revision.Spec.Storage.MountPath = "/other"
			case "size":
				r.Revision.Spec.Storage.Size = "2Gi"
			case "class":
				s.db.sql.Exec(`UPDATE volumes SET storage_class='foreign'`)
			case "missing-claim":
				s.db.sql.Exec(`UPDATE volumes SET pvc_uid=''`)
			case "stopped":
				s.db.sql.Exec(`UPDATE volumes SET app_id='original',state='bound'`)
			}
			if _, err := s.AcceptOperation(ctx, r); err == nil {
				t.Fatal("incompatible/associated volume reused")
			}
		})
	}
}

func TestConcurrentReuseAndDeletionHaveOneWinner(t *testing.T) {
	ctx := context.Background()
	s := newStore(t)
	v := retainedFixture(t, s)
	start := make(chan struct{})
	results := make(chan error, 2)
	var wg sync.WaitGroup
	wg.Add(2)
	go func() {
		defer wg.Done()
		<-start
		_, err := s.AcceptOperation(ctx, reuseFixture("racer", v))
		results <- err
	}()
	go func() {
		defer wg.Done()
		<-start
		_, err := s.BeginVolumeDeletion(ctx, v.ID, v.Version, v.ID, "admin", "")
		results <- err
	}()
	close(start)
	wg.Wait()
	close(results)
	wins := 0
	for err := range results {
		if err == nil {
			wins++
		}
	}
	if wins != 1 {
		t.Fatalf("wanted one winner, got %d", wins)
	}
}

func TestDeletionConfirmationVersionsReservationAndTombstone(t *testing.T) {
	ctx := context.Background()
	s := newStore(t)
	v := retainedFixture(t, s)
	for _, bad := range []struct {
		version      int64
		confirmation string
	}{{v.Version, "wrong"}, {v.Version + 1, v.ID}} {
		if _, err := s.BeginVolumeDeletion(ctx, v.ID, bad.version, bad.confirmation, "admin", ""); err == nil {
			t.Fatal("invalid deletion accepted")
		}
	}
	accepted, err := s.BeginVolumeDeletion(ctx, v.ID, v.Version, v.ID, "admin", "request")
	if err != nil || accepted.State != "deleting" {
		t.Fatal(err)
	}
	if _, err := s.AcceptOperation(ctx, reuseFixture("blocked", v)); err == nil {
		t.Fatal("deleting volume reused")
	}
	if err := s.MarkVolumeDeletionSubmitted(ctx, v.ID); err != nil {
		t.Fatal(err)
	}
	if err := s.RecordVolumeDeletion(ctx, v.ID, "deletion_blocked", "test failure"); err != nil {
		t.Fatal(err)
	}
	retry, err := s.BeginVolumeDeletion(ctx, v.ID, v.Version, v.ID, "admin", "")
	if err != nil || !retry.DeletionSubmitted {
		t.Fatalf("reservation/checkpoint lost: %+v %v", retry, err)
	}
	if err := s.RecordVolumeDeletion(ctx, v.ID, "deleted", ""); err != nil {
		t.Fatal(err)
	}
	replay, err := s.BeginVolumeDeletion(ctx, v.ID, v.Version, v.ID, "admin", "")
	if err != nil || replay.State != "deleted" || len(replay.ApplicationHistory) != 1 {
		t.Fatalf("completed retry: %+v %v", replay, err)
	}
	old, found, err := s.GetApplicationVolume(ctx, "original")
	if err != nil || !found || old.State != "deleted" {
		t.Fatal("deletion tombstone/history lost")
	}
	if _, err := s.AcceptOperation(ctx, reuseFixture("after-erase", v)); err == nil {
		t.Fatal("deleted volume reused")
	}
}
