package store

import (
	"bytes"
	"context"
	"crypto/sha256"
	"database/sql"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"testing/fstest"
	"time"

	"k8s-internal-platform/broker/internal/applications"
	"k8s-internal-platform/broker/internal/machine"
	"k8s-internal-platform/broker/internal/platform"
)

func TestTokenMigrationPreservesSixMigrationSourceAndRollsBackOnLedgerFailure(t *testing.T) {
	ctx := context.Background()
	path := filepath.Join(t.TempDir(), "prior.db")
	connection, err := sql.Open("sqlite", path)
	if err != nil {
		t.Fatal(err)
	}
	defer connection.Close()
	prior := &DB{sql: connection}
	files := fstest.MapFS{}
	entries, err := migrationFiles.ReadDir("migrations")
	if err != nil {
		t.Fatal(err)
	}
	for _, entry := range entries {
		if entry.Name() >= "0007" {
			continue
		}
		name := "migrations/" + entry.Name()
		data, err := migrationFiles.ReadFile(name)
		if err != nil {
			t.Fatal(err)
		}
		files[name] = &fstest.MapFile{Data: data}
	}
	if err := prior.migrateFrom(ctx, files); err != nil {
		t.Fatal(err)
	}
	_, err = connection.Exec(`INSERT INTO administrators VALUES('admin','hash','then','then');
 INSERT INTO sessions VALUES('session','admin','then','later',NULL);
 CREATE TRIGGER reject_token_ledger BEFORE INSERT ON schema_migrations BEGIN SELECT RAISE(ABORT,'injected failure'); END`)
	if err != nil {
		t.Fatal(err)
	}
	if err := prior.migrate(ctx); err == nil || !strings.Contains(err.Error(), "0007_machine_tokens.sql") {
		t.Fatal("expected 0007 ledger failure")
	}
	var count int
	if err := connection.QueryRow("SELECT count(*) FROM sqlite_master WHERE name='machine_tokens'").Scan(&count); err != nil || count != 0 {
		t.Fatal("partially committed token schema")
	}
	if _, err := connection.Exec("DROP TRIGGER reject_token_ledger"); err != nil {
		t.Fatal(err)
	}
	if err := prior.Close(); err != nil {
		t.Fatal(err)
	}
	db, err := Open(ctx, path)
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	if err := db.sql.QueryRow("SELECT count(*) FROM machine_tokens").Scan(&count); err != nil || count != 0 {
		t.Fatal("expected an empty token table")
	}
	if err := db.sql.QueryRow("SELECT count(*) FROM sessions WHERE id='session' AND admin_id='admin'").Scan(&count); err != nil || count != 1 {
		t.Fatal("lost original session")
	}
}

func TestMachineAdmissionRechecksPolicyAndPersistsOnlyHashAndActor(t *testing.T) {
	ctx := context.Background()
	path := filepath.Join(t.TempDir(), "machine.db")
	db, err := Open(ctx, path)
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	now := time.Now().UTC()
	db.SetClock(func() time.Time { return now })
	s := New(db)
	if err := s.CreateAdministrator(ctx, platform.Administrator{ID: "admin", PasswordHash: "hash"}); err != nil {
		t.Fatal(err)
	}
	req := newAccept("a", "example", "op", "rev", "admin-key", "admin-hash")
	if _, err := s.AcceptOperation(ctx, req); err != nil {
		t.Fatal(err)
	}
	original := "registry.example:5000/project/app@sha256:" + strings.Repeat("a", 64)
	if err := s.FreezeExecutionSpec(ctx, "rev", platform.FrozenSpec{ImageDigest: original}); err != nil {
		t.Fatal(err)
	}
	if err := s.MarkRevisionResult(ctx, "rev", platform.RevisionSucceeded); err != nil {
		t.Fatal(err)
	}
	if err := s.TransitionOperation(ctx, "op", platform.OperationSucceeded, "ready", ""); err != nil {
		t.Fatal(err)
	}
	value := machine.Generate()
	hash := sha256.Sum256([]byte(value))
	create := machine.Create{Scope: "deploy", ApplicationID: "a", Label: "release", LifetimeHours: 1}
	token, err := s.CreateMachineToken(ctx, create, hash, "admin", "issue")
	if err != nil {
		t.Fatal(err)
	}
	var blob []byte
	if err := db.sql.QueryRow("SELECT token_hash FROM machine_tokens WHERE id=?", token.ID).Scan(&blob); err != nil || !bytes.Equal(hash[:], blob) {
		t.Fatal("wrong stored verifier")
	}
	if _, err := s.AuthenticateMachine(ctx, hash); err != nil {
		t.Fatal(err)
	}
	factory := applications.Factory{IDs: platform.RandomIDGenerator{}, Clock: platform.SystemClock{}}
	app, err := s.GetApplication(ctx, "a")
	if err != nil {
		t.Fatal(err)
	}
	update := factory.NewUpdateRequest(app, platform.RevisionSpec{Replicas: 42}, 1, "machine-key", "intent", token.Actor(), "deployment")
	body := machine.Deployment{Hash: hash, Digest: "sha256:" + strings.Repeat("b", 64)}
	expectDenied := func(code platform.ErrorCode) {
		t.Helper()
		_, err := s.AcceptMachineDeployment(ctx, body, update)
		var e *platform.Error
		if !errors.As(err, &e) || e.Code != code {
			t.Fatalf("expected %s, got %v", code, err)
		}
	}
	// Advance the clock or change the repository between HTTP authentication and admission.
	now = token.ExpiresAt
	expectDenied(platform.CodeUnauthenticated)
	now = token.CreatedAt
	if _, err := db.sql.Exec("UPDATE revisions SET image_digest=? WHERE id='rev'", strings.Replace(original, "project", "other", 1)); err != nil {
		t.Fatal(err)
	}
	expectDenied(platform.CodeForbidden)
	if _, err := db.sql.Exec("UPDATE revisions SET image_digest=? WHERE id='rev'", original); err != nil {
		t.Fatal(err)
	}
	accepted, err := s.AcceptMachineDeployment(ctx, body, update)
	if err != nil {
		t.Fatal(err)
	}
	if err := s.RevokeMachineToken(ctx, token.ID, "admin", "revoke"); err != nil {
		t.Fatal(err)
	}
	expectDenied(platform.CodeUnauthenticated) // Even an already accepted idempotency key.
	if _, err := s.AuthenticateMachine(ctx, hash); err == nil {
		t.Fatal("revocation not effective")
	}
	op, ok, err := s.ClaimNextOperation(ctx)
	if err != nil || !ok || op.ID != accepted.OperationID {
		t.Fatal("accepted operation lost on revocation")
	}
	revision, err := s.GetRevision(ctx, op.TargetRevision)
	if err != nil || revision.Actor != token.Actor() || revision.Spec.Replicas != 1 || revision.Spec.Image != token.Repository+"@"+body.Digest {
		t.Fatal("unexpected worker input")
	}
	for _, row := range [][4]string{{"admin", "token.create", token.ID, "issue"}, {token.Actor(), "operation.update", "a", "deployment"}, {"admin", "token.revoke", token.ID, "revoke"}} {
		var n int
		if err := db.sql.QueryRow("SELECT count(*) FROM audit_events WHERE actor=? AND action=? AND target=? AND request_id=?", row[0], row[1], row[2], row[3]).Scan(&n); err != nil || n != 1 {
			t.Fatal("missing audit attribution", row)
		}
	}
	for _, file := range []string{path, path + "-wal"} {
		data, err := os.ReadFile(file)
		if err != nil || bytes.Contains(data, []byte(value)) {
			t.Fatal("missing SQLite evidence or plaintext credential in SQLite")
		}
	}
}
