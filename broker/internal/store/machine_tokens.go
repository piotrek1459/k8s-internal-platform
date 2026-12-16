package store

import (
	"context"
	"database/sql"
	"errors"
	"time"

	"k8s-internal-platform/broker/internal/machine"
	"k8s-internal-platform/broker/internal/platform"
)

const tokenColumns = "id, label, app_id, repository, scope, issued_by, created_at, expires_at, revoked_at"

func scanToken(row interface{ Scan(...any) error }) (machine.Token, error) {
	var t machine.Token
	var created, expires string
	var revoked sql.NullString
	if err := row.Scan(&t.ID, &t.Label, &t.ApplicationID, &t.Repository, &t.Scope, &t.IssuedBy, &created, &expires, &revoked); err != nil {
		return t, err
	}
	t.CreatedAt, t.ExpiresAt = parseTime(created), parseTime(expires)
	t.RevokedAt = parseTimePtr(revoked)
	return t, nil
}

func (s *Store) ListMachineTokens(ctx context.Context) ([]machine.Token, error) {
	rows, err := s.db.sql.QueryContext(ctx, "SELECT "+tokenColumns+" FROM machine_tokens ORDER BY created_at DESC, id")
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	items := []machine.Token{}
	for rows.Next() {
		t, err := scanToken(rows)
		if err != nil {
			return nil, err
		}
		items = append(items, t)
	}
	return items, rows.Err()
}

func tokenAudit(ctx context.Context, tx *sql.Tx, actor, action, id, now, requestID string) error {
	_, err := tx.ExecContext(ctx, `INSERT INTO audit_events(actor,action,target,at,outcome,request_id)
 VALUES(?,?,?,?,'succeeded',?)`, actor, action, id, now, requestID)
	return err
}

func (s *Store) CreateMachineToken(ctx context.Context, c machine.Create, hash [32]byte, issuer, requestID string) (machine.Token, error) {
	var empty machine.Token
	if err := c.Validate(); err != nil {
		return empty, err
	}
	tx, err := s.db.sql.BeginTx(ctx, nil)
	if err != nil {
		return empty, err
	}
	defer tx.Rollback()
	var image string
	err = tx.QueryRowContext(ctx, `SELECT r.image_digest FROM applications a JOIN revisions r
 ON r.id=a.last_successful_revision AND r.app_id=a.id WHERE a.id=? AND a.deleted=0
 AND r.frozen=1 AND r.result='succeeded' AND r.image_digest IS NOT NULL`, c.ApplicationID).Scan(&image)
	if errors.Is(err, sql.ErrNoRows) {
		return empty, platform.Errorf(platform.CodeConflict, "select an existing application with a successful deployment")
	}
	if err != nil {
		return empty, err
	}
	repo, err := machine.Repository(image)
	if err != nil {
		return empty, err
	}
	now := s.db.now()
	token := machine.Token{ID: platform.RandomIDGenerator{}.NewID("mt"), Label: c.Label, ApplicationID: c.ApplicationID, Repository: repo,
		Scope: c.Scope, IssuedBy: issuer, CreatedAt: now, ExpiresAt: now.Add(time.Duration(c.LifetimeHours) * time.Hour)}
	_, err = tx.ExecContext(ctx, `INSERT INTO machine_tokens(id,token_hash,label,app_id,repository,scope,issued_by,created_at,expires_at)
 VALUES(?,?,?,?,?,?,?,?,?)`, token.ID, hash[:], token.Label, token.ApplicationID, repo, token.Scope, issuer, formatTime(now), formatTime(token.ExpiresAt))
	if err != nil {
		return empty, err
	}
	if err = tokenAudit(ctx, tx, issuer, "token.create", token.ID, formatTime(now), requestID); err != nil {
		return empty, err
	}
	return token, tx.Commit()
}

func (s *Store) RevokeMachineToken(ctx context.Context, id, actor, requestID string) error {
	tx, err := s.db.sql.BeginTx(ctx, nil)
	if err != nil {
		return err
	}
	defer tx.Rollback()
	now := s.nowString()
	result, err := tx.ExecContext(ctx, "UPDATE machine_tokens SET revoked_at=? WHERE id=? AND revoked_at IS NULL", now, id)
	if err != nil {
		return err
	}
	n, err := result.RowsAffected()
	if err != nil {
		return err
	}
	if n == 0 {
		var exists int
		err = tx.QueryRowContext(ctx, "SELECT 1 FROM machine_tokens WHERE id=?", id).Scan(&exists)
		if errors.Is(err, sql.ErrNoRows) {
			return platform.Errorf(platform.CodeNotFound, "machine token not found")
		}
		return err // Repeated revocations are harmless and keep the original timestamp.
	}
	if err = tokenAudit(ctx, tx, actor, "token.revoke", id, now, requestID); err != nil {
		return err
	}
	return tx.Commit()
}

type tokenReader interface {
	QueryRowContext(context.Context, string, ...any) *sql.Row
}

func (s *Store) authenticateMachine(ctx context.Context, db tokenReader, hash [32]byte) (machine.Token, error) {
	token, err := scanToken(db.QueryRowContext(ctx, "SELECT "+tokenColumns+` FROM machine_tokens
 WHERE token_hash=? AND revoked_at IS NULL AND EXISTS
 (SELECT 1 FROM applications a WHERE a.id=machine_tokens.app_id AND a.deleted=0)`, hash[:]))
	if errors.Is(err, sql.ErrNoRows) || (err == nil && (!s.db.now().Before(token.ExpiresAt) || (token.Scope != machine.Read && token.Scope != machine.Deploy))) {
		return machine.Token{}, machine.Unauthorized()
	}
	return token, err
}

func (s *Store) AuthenticateMachine(ctx context.Context, hash [32]byte) (machine.Token, error) {
	return s.authenticateMachine(ctx, s.db.sql, hash)
}

// Revocation, expiry and scope are checked again inside the admission transaction,
// including for an idempotent retry. Once committed, the worker owns the operation.
func (s *Store) AcceptMachineDeployment(ctx context.Context, deployment machine.Deployment, req platform.AcceptRequest) (platform.AcceptResult, error) {
	return s.acceptOperation(ctx, req, &deployment)
}

func (s *Store) authorizeDeployment(ctx context.Context, tx *sql.Tx, deployment machine.Deployment, req *platform.AcceptRequest) error {
	token, err := s.authenticateMachine(ctx, tx, deployment.Hash)
	if err != nil {
		return err
	}
	if token.Scope != machine.Deploy || token.ApplicationID != req.Application.ID || req.Actor != token.Actor() ||
		req.Revision.Actor != token.Actor() || req.Revision.AppID != token.ApplicationID || req.Op.AppID != token.ApplicationID ||
		req.IsNewApp || req.Type != platform.OperationUpdate || req.Op.Type != platform.OperationUpdate ||
		req.Revision.Frozen != nil || req.Volume != nil {
		return platform.Errorf(platform.CodeForbidden, "deployment is outside the token scope")
	}
	// Copy only the most recent successful spec. A failed or in-flight candidate
	// must never become an automation request's configuration.
	rev, err := scanRevision(tx.QueryRowContext(ctx, `SELECT `+revisionColumns+` FROM revisions
 WHERE app_id=? AND id=(SELECT last_successful_revision FROM applications WHERE id=?) AND result='succeeded'`, token.ApplicationID, token.ApplicationID))
	if errors.Is(err, sql.ErrNoRows) || (err == nil && rev.Frozen == nil) {
		return platform.Errorf(platform.CodeConflict, "a successful revision is required")
	}
	if err != nil {
		return err
	}
	repo, err := machine.Repository(rev.Frozen.ImageDigest)
	if err != nil || repo != token.Repository {
		return platform.Errorf(platform.CodeForbidden, "the application repository has changed; issue a new token")
	}
	image, err := token.Image(deployment.Digest)
	if err != nil {
		return err
	}
	req.Revision.Spec = rev.Spec
	req.Revision.Spec.Image = image
	return nil
}
