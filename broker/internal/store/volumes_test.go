package store

import (
	"context"
	"testing"

	"k8s-internal-platform/broker/internal/platform"
)

func storageAccept(app string) platform.AcceptRequest {
	r := newAccept(app, app, "op_"+app, "rev_"+app, "key_"+app, "hash_"+app)
	r.Revision.Spec.Storage = &platform.StorageSpec{Size: "1Gi", MountPath: "/data", VolumeID: "vol_" + app}
	r.Volume = &platform.Volume{ID: "vol_" + app, PVCName: platform.VolumeClaimName("vol_" + app), AppID: app, StorageClass: platform.ApplicationStorageClass, RequestedSize: "1Gi", MountPath: "/data", CreationNonce: "intent_" + app}
	return r
}

func TestVolumeReservationAtomicReplayAndRollback(t *testing.T) {
	ctx := context.Background()
	s := newStore(t)
	req := storageAccept("one")
	res, err := s.AcceptOperation(ctx, req)
	if err != nil {
		t.Fatal(err)
	}
	replay := storageAccept("retry")
	replay.IdempotencyKey = req.IdempotencyKey
	replay.RequestHash = req.RequestHash
	got, err := s.AcceptOperation(ctx, replay)
	if err != nil || got.OperationID != res.OperationID || !got.Deduplicated {
		t.Fatalf("replay: %+v %v", got, err)
	}
	if _, err := s.GetVolume(ctx, replay.Volume.ID); err == nil {
		t.Fatal("replay allocated a second volume")
	}
	bad := storageAccept("bad")
	bad.Op.ID = req.Op.ID
	if _, err := s.AcceptOperation(ctx, bad); err == nil {
		t.Fatal("injected duplicate operation accepted")
	}
	if _, err := s.GetVolume(ctx, bad.Volume.ID); err == nil {
		t.Fatal("failed transaction retained a reservation")
	}
	if _, err := s.GetApplication(ctx, "bad"); err == nil {
		t.Fatal("failed transaction retained an application")
	}
}

func TestVolumeIdentityFreezeAndRetainedDeletion(t *testing.T) {
	ctx := context.Background()
	s := newStore(t)
	req := storageAccept("notes")
	if _, err := s.AcceptOperation(ctx, req); err != nil {
		t.Fatal(err)
	}
	o := platform.ClaimObservation{PVCUID: "claim-original", PVName: "pv-original", PVUID: "pv-uid", Phase: "Bound"}
	if err := s.RecordVolumeObservation(ctx, req.Volume.ID, o); err != nil {
		t.Fatal(err)
	}
	v, err := s.GetVolume(ctx, req.Volume.ID)
	if err != nil {
		t.Fatal(err)
	}
	identity := v.Identity()
	if err := s.FreezeExecutionSpec(ctx, req.Revision.ID, platform.FrozenSpec{ImageDigest: "image@sha256:a", Storage: &identity}); err != nil {
		t.Fatal(err)
	}
	if err := s.FreezeExecutionSpec(ctx, req.Revision.ID, platform.FrozenSpec{ImageDigest: "changed"}); err != nil {
		t.Fatal(err)
	}
	rev, err := s.GetRevision(ctx, req.Revision.ID)
	if err != nil || rev.Frozen.Storage == nil || *rev.Frozen.Storage != identity {
		t.Fatalf("snapshot lost: %+v %v", rev, err)
	}
	o.PVCUID = "claim-replacement"
	if err := s.RecordVolumeObservation(ctx, v.ID, o); err == nil {
		t.Fatal("replacement claim adopted")
	}
	o.PVCUID = v.PVCUID
	o.PVUID = "replacement-pv"
	if err := s.RecordVolumeObservation(ctx, v.ID, o); err == nil {
		t.Fatal("replacement PV adopted")
	}
	if err := s.TransitionOperation(ctx, req.Op.ID, platform.OperationSucceeded, "done", ""); err != nil {
		t.Fatal(err)
	}
	app, _ := s.GetApplication(ctx, req.Application.ID)
	del := platform.AcceptRequest{Type: platform.OperationDelete, Application: app, ExpectVersion: app.Version,
		Revision: platform.Revision{ID: "rev_delete", AppID: app.ID, Number: 2}, Op: platform.Operation{ID: "op_delete", AppID: app.ID, Type: platform.OperationDelete, TargetRevision: "rev_delete"}}
	if _, err := s.AcceptOperation(ctx, del); err != nil {
		t.Fatal(err)
	}
	if err := s.TransitionDeleteOperation(ctx, del.Op.ID); err != nil {
		t.Fatal(err)
	}
	v, found, err := s.GetApplicationVolume(ctx, app.ID)
	if err != nil || !found || v.AppID != "" || v.FormerAppID != app.ID || v.State != "retained" || v.PVCUID != identity.UID {
		t.Fatalf("retention: %+v %v", v, err)
	}
}

func TestPersistentMutationsCannotReplaceOrRemoveStorage(t *testing.T) {
	for _, change := range []string{"remove", "replace", "resize", "mount", "scale"} {
		t.Run(change, func(t *testing.T) {
			ctx := context.Background()
			s := newStore(t)
			r := storageAccept("notes")
			if _, err := s.AcceptOperation(ctx, r); err != nil {
				t.Fatal(err)
			}
			if err := s.TransitionOperation(ctx, r.Op.ID, platform.OperationSucceeded, "done", ""); err != nil {
				t.Fatal(err)
			}
			app, _ := s.GetApplication(ctx, "notes")
			spec := r.Revision.Spec
			copy := *spec.Storage
			spec.Storage = &copy
			switch change {
			case "remove":
				spec.Storage = nil
			case "replace":
				spec.Storage.VolumeID = "other"
			case "resize":
				spec.Storage.Size = "2Gi"
			case "mount":
				spec.Storage.MountPath = "/other"
			case "scale":
				spec.Replicas = 2
			}
			_, err := s.AcceptOperation(ctx, platform.AcceptRequest{Type: platform.OperationUpdate, Application: app, ExpectVersion: app.Version, Revision: platform.Revision{ID: "next", AppID: app.ID, Number: 2, Spec: spec}, Op: platform.Operation{ID: "next-op", AppID: app.ID, Type: platform.OperationUpdate, TargetRevision: "next"}})
			if err == nil {
				t.Fatal("storage invariant bypassed")
			}
			after, _ := s.GetApplication(ctx, app.ID)
			if after.Version != app.Version {
				t.Fatal("failed accept changed version")
			}
		})
	}
}
