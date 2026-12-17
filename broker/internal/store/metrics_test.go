package store

import (
	"slices"
	"testing"
	"time"

	"k8s-internal-platform/broker/internal/platform"
)

type observation struct {
	action  platform.OperationType
	outcome platform.OperationState
	elapsed time.Duration
}

func observeStore(t *testing.T) (*Store, *time.Time, *[]observation) {
	t.Helper()
	var seen []observation
	s := newStore(t).WithOperationObserver(func(a platform.OperationType, o platform.OperationState, d time.Duration) {
		seen = append(seen, observation{a, o, d})
	})
	now := time.Date(2026, 1, 1, 0, 0, 0, 0, time.UTC)
	s.db.SetClock(func() time.Time { return now })
	if _, err := s.AcceptOperation(t.Context(), newAccept("app_1", "notes", "op_1", "rev_1", "k1", "hash-a")); err != nil {
		t.Fatal(err)
	}
	return s, &now, &seen
}

func assertActive(t *testing.T, s *Store, state platform.OperationState) {
	t.Helper()
	counts, err := s.ActiveOperationCounts(t.Context())
	if err != nil {
		t.Fatal(err)
	}
	if state == "" && len(counts) != 0 || state != "" && (counts[state] != 1 || len(counts) != 1) {
		t.Fatalf("active=%v, expected only %q", counts, state)
	}
}

func secondRequest(action platform.OperationType) platform.AcceptRequest {
	req := newAccept("app_1", "notes", "op_2", "rev_2", "k2", "hash-b")
	req.Type, req.Op.Type = action, action
	req.IsNewApp, req.ExpectVersion, req.Revision.Number = false, 1, 2
	return req
}

func TestRecoveryMetricsCountOneCommittedCompletion(t *testing.T) {
	ctx := t.Context()
	s, now, seen := observeStore(t)
	assertActive(t, s, platform.OperationQueued)
	*now = now.Add(10 * time.Second)
	if _, ok, err := s.ClaimNextOperation(ctx); err != nil || !ok {
		t.Fatalf("claim: %v %v", ok, err)
	}
	assertActive(t, s, platform.OperationRunning)
	if err := s.TransitionOperation(ctx, "op_1", platform.OperationNeedsAttention, "blocked", ""); err != nil {
		t.Fatal(err)
	}
	assertActive(t, New(s.db), platform.OperationNeedsAttention)
	if _, err := s.RetryRecovery(ctx, "app_1", 1); err != nil {
		t.Fatal(err)
	}
	assertActive(t, s, platform.OperationRecovering)
	if len(*seen) != 0 {
		t.Fatal("counted nonterminal work")
	}
	*now = now.Add(5 * time.Minute)
	for range 2 {
		if err := s.TransitionOperation(ctx, "op_1", platform.OperationFailed, "failed", ""); err != nil {
			t.Fatal(err)
		}
	}
	assertActive(t, s, "")
	if !slices.Equal(*seen, []observation{{platform.OperationCreate, platform.OperationFailed, 310 * time.Second}}) {
		t.Fatalf("observations=%v", *seen)
	}
}

func TestRollbackAndReplayDoNotInflateBlockedRemoval(t *testing.T) {
	ctx := t.Context()
	s, now, seen := observeStore(t)
	if err := s.TransitionOperation(ctx, "op_1", platform.OperationNeedsAttention, "blocked", ""); err != nil {
		t.Fatal(err)
	}
	*now = now.Add(time.Minute)
	req := secondRequest(platform.OperationDelete)
	bad := req
	bad.Op.ID = "op_1" // Force a rollback after supersession, during the new operation insert.
	if _, err := s.AcceptOperation(ctx, bad); err == nil {
		t.Fatal("duplicate operation accepted")
	}
	assertActive(t, s, platform.OperationNeedsAttention)
	if len(*seen) != 0 {
		t.Fatal("counted rolled-back supersession")
	}
	if _, err := s.AcceptOperation(ctx, req); err != nil {
		t.Fatal(err)
	}
	*now = now.Add(time.Second)
	if err := s.TransitionDeleteOperation(ctx, "op_2"); err != nil {
		t.Fatal(err)
	}
	if res, err := s.AcceptOperation(ctx, req); err != nil || !res.Deduplicated {
		t.Fatalf("delete replay: %v %v", res, err)
	}
	assertActive(t, s, "")
	want := []observation{{platform.OperationCreate, platform.OperationFailed, time.Minute}, {platform.OperationDelete, platform.OperationSucceeded, time.Second}}
	if !slices.Equal(*seen, want) {
		t.Fatalf("observations=%v", *seen)
	}
}

func TestRestoredUpdateIsAFailedOperation(t *testing.T) {
	ctx := t.Context()
	s, now, seen := observeStore(t)
	*now = now.Add(time.Second)
	if err := s.MarkRevisionResult(ctx, "rev_1", platform.RevisionSucceeded); err != nil {
		t.Fatal(err)
	}
	if err := s.TransitionOperation(ctx, "op_1", platform.OperationSucceeded, "succeeded", ""); err != nil {
		t.Fatal(err)
	}
	if _, err := s.AcceptOperation(ctx, secondRequest(platform.OperationUpdate)); err != nil {
		t.Fatal(err)
	}
	*now = now.Add(45 * time.Second)
	if err := s.RestoreApplication(ctx, "op_2", "rev_1"); err != nil {
		t.Fatal(err)
	}
	assertActive(t, s, "")
	want := []observation{{platform.OperationCreate, platform.OperationSucceeded, time.Second}, {platform.OperationUpdate, platform.OperationFailed, 45 * time.Second}}
	if !slices.Equal(*seen, want) {
		t.Fatalf("observations=%v", *seen)
	}
}
