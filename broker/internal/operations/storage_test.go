package operations

import (
	"context"
	"errors"
	"testing"

	"k8s-internal-platform/broker/internal/applications"
	"k8s-internal-platform/broker/internal/platform"
	"k8s-internal-platform/broker/internal/store"
	"k8s-internal-platform/broker/internal/volumes"
)

type volumeCluster struct {
	observation               platform.ClaimObservation
	quiesceError, errorVerify error
	creates, quiesces         int
}

func (c *volumeCluster) EnsureClaim(context.Context, platform.Volume) (platform.ClaimObservation, error) {
	c.creates++
	return c.observation, nil
}
func (c *volumeCluster) InspectClaim(context.Context, platform.Volume) (platform.ClaimObservation, error) {
	return c.observation, c.errorVerify
}
func (c *volumeCluster) QuiesceVolume(context.Context, string, platform.Volume) error {
	c.quiesces++
	return c.quiesceError
}
func (c *volumeCluster) VerifyVolumeUnused(context.Context, platform.Volume) error {
	return c.quiesceError
}

type storageHelm struct {
	fakeHelm
	applies []string
	onApply func(platform.Revision) error
}

func (h *storageHelm) PrepareExecution(_ string, r platform.Revision) (platform.FrozenSpec, error) {
	f := *r.Frozen
	f.ChartArtifactDigest = "chart"
	f.ChartVersion = "0.1.5"
	f.ValuesHash = "values"
	return f, nil
}
func (h *storageHelm) InstallOrUpgrade(ctx context.Context, id string, r platform.Revision) (platform.ReleaseStatus, error) {
	h.applies = append(h.applies, r.ID)
	if h.onApply != nil {
		if err := h.onApply(r); err != nil {
			return platform.ReleaseStatus{}, err
		}
	}
	return h.fakeHelm.InstallOrUpgrade(ctx, id, r)
}
func (h *storageHelm) VerifyTarget(context.Context, string, platform.Revision) error { return nil }

func persistentRequest(t *testing.T, st *store.Store) platform.AcceptRequest {
	t.Helper()
	f := applications.Factory{IDs: platform.RandomIDGenerator{}, Clock: platform.SystemClock{}}
	r := f.NewCreateRequest("data-app", platform.RevisionSpec{Image: "example/app@sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", Profile: platform.ProfileHTTP, Replicas: 1, Storage: &platform.StorageSpec{Size: "1Gi", MountPath: "/data"}}, "create-key", "create-hash", "admin", "")
	if _, err := st.AcceptOperation(context.Background(), r); err != nil {
		t.Fatal(err)
	}
	return r
}

func TestPersistentStorageFailureKeepsMutationLockAndRetriesOriginalIntent(t *testing.T) {
	ctx := context.Background()
	st := newStore(t)
	req := persistentRequest(t, st)
	h := &storageHelm{}
	c := &volumeCluster{observation: platform.ClaimObservation{PVCUID: "original-claim", PVName: "pv", PVUID: "pv-uid", Phase: "Bound"}, quiesceError: errors.New("writer remains")}
	s := &volumes.Service{Store: st, Cluster: c}
	w := NewWorker(st, h, nil, nil, platform.SystemClock{}, discard()).WithStorage(s)
	w.DrainOnce(ctx)
	op, _ := st.GetOperation(ctx, req.Op.ID)
	app, _ := st.GetApplication(ctx, req.Application.ID)
	if op.State != platform.OperationNeedsAttention || app.ActiveOperationID != op.ID || len(h.applies) != 0 {
		t.Fatalf("unsafe quiescence outcome: %+v %+v", op, app)
	}
	rev, _ := st.GetRevision(ctx, req.Revision.ID)
	if rev.Frozen == nil || rev.Frozen.Storage == nil || rev.Frozen.Storage.UID != "original-claim" {
		t.Fatal("durable storage identity missing")
	}
	c.quiesceError = nil
	if _, err := st.RetryRecovery(ctx, app.ID, app.Version); err != nil {
		t.Fatal(err)
	}
	w.DrainOnce(ctx)
	after, _ := st.GetRevision(ctx, rev.ID)
	op, _ = st.GetOperation(ctx, op.ID)
	if op.State != platform.OperationSucceeded || *after.Frozen.Storage != *rev.Frozen.Storage || c.creates != 1 {
		t.Fatalf("retry changed identity or allocated storage: %+v creates=%d", op, c.creates)
	}
}

func TestPersistentFailedUpdateRestoresSameVolumeAndRetainsCandidate(t *testing.T) {
	ctx := context.Background()
	st := newStore(t)
	req := persistentRequest(t, st)
	c := &volumeCluster{observation: platform.ClaimObservation{PVCUID: "claim", PVName: "pv", PVUID: "pv-uid", Phase: "Bound"}}
	h := &storageHelm{}
	s := &volumes.Service{Store: st, Cluster: c}
	w := NewWorker(st, h, nil, nil, platform.SystemClock{}, discard()).WithStorage(s)
	w.DrainOnce(ctx)
	app, current, _ := st.GetApplicationWithRevision(ctx, req.Application.ID)
	f := applications.Factory{IDs: platform.RandomIDGenerator{}, Clock: platform.SystemClock{}}
	spec := current.Spec
	spec.Environment = map[string]string{"candidate": "yes"}
	next := f.NewUpdateRequest(app, spec, app.Version, "update-key", "update-hash", "admin", "")
	if _, err := st.AcceptOperation(ctx, next); err != nil {
		t.Fatal(err)
	}
	h.onApply = func(r platform.Revision) error {
		if r.ID == next.Revision.ID {
			return errors.New("unhealthy candidate")
		}
		return nil
	}
	w.DrainOnce(ctx)
	app, restored, _ := st.GetApplicationWithRevision(ctx, app.ID)
	op, _ := st.GetOperation(ctx, next.Op.ID)
	candidate, _ := st.GetRevision(ctx, next.Revision.ID)
	if op.State != platform.OperationFailed || op.Stage != "restored" || app.ActiveOperationID != "" || restored.ID != current.ID || candidate.Result != platform.RevisionFailed {
		t.Fatalf("restoration failed: %+v %+v", app, op)
	}
	if *candidate.Frozen.Storage != *current.Frozen.Storage || c.quiesces != 3 {
		t.Fatal("candidate/restoration did not use the same guarded volume")
	}
	v, err := st.GetVolume(ctx, req.Volume.ID)
	if err != nil || v.PVCUID != "claim" || v.AppID != app.ID {
		t.Fatal("restoration changed volume reservation")
	}
}

func TestPersistentDeletionDoesNotDetachOnFailedVerification(t *testing.T) {
	ctx := context.Background()
	st := newStore(t)
	req := persistentRequest(t, st)
	c := &volumeCluster{observation: platform.ClaimObservation{PVCUID: "claim", Phase: "Pending"}}
	h := &storageHelm{}
	s := &volumes.Service{Store: st, Cluster: c}
	w := NewWorker(st, h, nil, nil, platform.SystemClock{}, discard()).WithStorage(s)
	// Delete a blocked initial create that did not become ready.
	w.DrainOnce(ctx)
	app, _ := st.GetApplication(ctx, req.Application.ID)
	f := applications.Factory{IDs: platform.RandomIDGenerator{}, Clock: platform.SystemClock{}}
	del := f.NewDeleteRequest(app, app.Version, "delete-key", "delete-hash", "admin", "")
	if _, err := st.AcceptOperation(ctx, del); err != nil {
		t.Fatal(err)
	}
	c.quiesceError = errors.New("consumer cannot be verified")
	w.DrainOnce(ctx)
	app, _ = st.GetApplication(ctx, app.ID)
	v, _ := st.GetVolume(ctx, req.Volume.ID)
	if app.Deleted || app.ActiveOperationID != del.Op.ID || v.AppID != app.ID {
		t.Fatal("unverified deletion released storage")
	}
	c.quiesceError = nil
	if _, err := st.RetryRecovery(ctx, app.ID, app.Version); err != nil {
		t.Fatal(err)
	}
	w.DrainOnce(ctx)
	app, _ = st.GetApplication(ctx, app.ID)
	v, _ = st.GetVolume(ctx, v.ID)
	if !app.Deleted || v.AppID != "" || v.State != "retained" || v.PVCUID != "claim" {
		t.Fatal("verified delete did not retain the volume")
	}
}
