package store

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"fmt"

	"k8s-internal-platform/broker/internal/machine"
	"k8s-internal-platform/broker/internal/platform"
)

// AcceptOperation durably accepts one mutation in a single transaction. It is the
// only path that admits new work, and it enforces three invariants from
// docs/api-and-data.md:
//
//   - Idempotency: a prior operation with the same (app, idempotency key) returns
//     the original result. If the stored request hash differs, the key is being
//     reused for a different body and IDEMPOTENCY_CONFLICT (409) is returned.
//   - Optimistic concurrency: for an existing application the caller's expected
//     version must match the stored version, else VERSION_CONFLICT (412).
//   - Single active operation: an application already holding an active operation
//     rejects new work with CONFLICT (409); this is also the NeedsAttention block.
//
// On success it writes {application (new or version-bumped), candidate revision,
// operation, first operation event, audit event} and sets the application's
// active operation. Any failure rolls the whole transaction back, so no partial
// state is observable.
func (s *Store) AcceptOperation(ctx context.Context, req platform.AcceptRequest) (platform.AcceptResult, error) {
	return s.acceptOperation(ctx, req, nil)
}

func (s *Store) acceptOperation(ctx context.Context, req platform.AcceptRequest, deployment *machine.Deployment) (platform.AcceptResult, error) {
	tx, err := s.db.sql.BeginTx(ctx, nil)
	if err != nil {
		return platform.AcceptResult{}, fmt.Errorf("begin: %w", err)
	}
	// Roll back on any early return; a successful Commit makes this a no-op.
	committed := false
	defer func() {
		if !committed {
			_ = tx.Rollback()
		}
	}()

	if deployment != nil {
		if err := s.authorizeDeployment(ctx, tx, *deployment, &req); err != nil {
			return platform.AcceptResult{}, err
		}
	}

	// Idempotency replay: a prior operation with the same key returns the original
	// result. This runs for creates too — a retried create mints a fresh candidate
	// app ID each attempt, so the client-supplied key is the only stable identity
	// that ties the retry back to the first submission.
	if req.IdempotencyKey != "" {
		if res, found, err := lookupIdempotent(ctx, tx, req.IdempotencyKey, req.RequestHash); err != nil {
			return platform.AcceptResult{}, err
		} else if found {
			committed = true // nothing written; release the deferred rollback cleanly
			_ = tx.Rollback()
			return res, nil
		}
	}

	// A caller may retry an older accepted intent, but a newly admitted
	// update must be based on the version the factory actually read.
	if deployment != nil && req.Application.Version != req.ExpectVersion {
		return platform.AcceptResult{}, platform.Errorf(platform.CodeVersionConflict, "application version has changed")
	}
	now := s.nowString()
	var blocked operationStart

	if req.IsNewApp {
		if err := insertApplication(ctx, tx, req.Application, now); err != nil {
			return platform.AcceptResult{}, err
		}
	} else {
		if req.Type == platform.OperationDelete {
			if err := supersedeBlockedCreate(ctx, tx, req.Application.ID, req.ExpectVersion, now, &blocked); err != nil {
				return platform.AcceptResult{}, err
			}
		}
		// Lock + version check + active-operation check in one guarded update.
		if err := guardExistingApplication(ctx, tx, req.Application.ID, req.ExpectVersion); err != nil {
			return platform.AcceptResult{}, err
		}
	}

	if err := reserveApplicationVolume(ctx, tx, &req, now); err != nil {
		return platform.AcceptResult{}, err
	}
	if id := req.Revision.Spec.RegistryCredentialID; id != "" {
		var exists int
		if err := tx.QueryRowContext(ctx, `SELECT COUNT(*) FROM registry_credentials WHERE id = ? AND k8s_secret_name <> '' AND verification_status <> 'deleting'`, id).Scan(&exists); err != nil {
			return platform.AcceptResult{}, err
		}
		if exists != 1 {
			return platform.AcceptResult{}, platform.FieldErrorf(platform.CodeInvalidInput, "registryCredentialId", "registry credential is unavailable")
		}
	}
	if req.Type != platform.OperationDelete {
		if exposure := req.Revision.Spec.Exposure; exposure.Mode == platform.ExposureLAN {
			var references int
			if err := tx.QueryRowContext(ctx, `SELECT COUNT(*) FROM revisions r
				JOIN applications a ON a.id = r.app_id
				WHERE a.deleted = 0 AND a.id <> ?
				AND json_extract(r.spec_json, '$.Exposure.Mode') = 'lan'
				AND json_extract(r.spec_json, '$.Exposure.Hostname') = ?
				AND (r.result IN ('pending','succeeded') OR EXISTS
					(SELECT 1 FROM operations o WHERE o.target_revision = r.id
					AND o.state NOT IN ('succeeded','failed')))`, req.Application.ID, exposure.Hostname).Scan(&references); err != nil {
				return platform.AcceptResult{}, err
			}
			if references != 0 {
				return platform.AcceptResult{}, platform.FieldErrorf(platform.CodeConflict, "exposure.hostname", "LAN hostname is reserved by another application or its rollback history")
			}
		}
		refs := append([]platform.SecretRef(nil), req.Revision.Spec.SecretRefs...)
		if req.Revision.Frozen != nil {
			refs = append(refs, req.Revision.Frozen.SecretVersions...)
		}
		for _, ref := range refs {
			var exists int
			if err := tx.QueryRowContext(ctx, `SELECT COUNT(*) FROM secret_versions v JOIN secrets s ON s.id = v.secret_id
				WHERE s.id = ? AND s.deleting = 0 AND v.version = ?`, ref.SecretID, ref.Version).Scan(&exists); err != nil {
				return platform.AcceptResult{}, err
			}
			if exists != 1 {
				return platform.AcceptResult{}, platform.FieldErrorf(platform.CodeInvalidInput, "secretRefs", "secret version is unavailable or deletion is pending")
			}
		}
	}
	if err := insertRevision(ctx, tx, req.Revision, now); err != nil {
		return platform.AcceptResult{}, err
	}
	if err := insertOperation(ctx, tx, req, now); err != nil {
		return platform.AcceptResult{}, err
	}
	// Point the application at the new desired revision and take the active-op lock.
	if _, err := tx.ExecContext(ctx,
		`UPDATE applications SET desired_revision_id = ?, active_operation_id = ?, updated_at = ?
		 WHERE id = ?`,
		req.Revision.ID, req.Operation().ID, now, req.Application.ID); err != nil {
		return platform.AcceptResult{}, fmt.Errorf("link operation: %w", err)
	}
	if err := insertFirstEvent(ctx, tx, req, now); err != nil {
		return platform.AcceptResult{}, err
	}
	if err := insertAudit(ctx, tx, req, now); err != nil {
		return platform.AcceptResult{}, err
	}

	if err := tx.Commit(); err != nil {
		return platform.AcceptResult{}, fmt.Errorf("commit: %w", err)
	}
	committed = true
	s.completed(blocked, platform.OperationFailed, now)
	return platform.AcceptResult{
		ApplicationID: req.Application.ID,
		OperationID:   req.Operation().ID,
		State:         platform.OperationQueued,
	}, nil
}

// supersedeBlockedCreate permits explicit removal of an initial deployment that
// cannot be restored. It never bypasses a running operation or abandons a prior
// successful application. Supersession and delete acceptance share a transaction:
// any later failure restores the original lock and evidence unchanged.
func supersedeBlockedCreate(ctx context.Context, tx *sql.Tx, appID string, version int64, now string, blocked *operationStart) error {
	var opID, revisionID string
	var current int64
	err := tx.QueryRowContext(ctx, `SELECT o.id, o.target_revision, a.version, o.type, o.state, o.created_at
		FROM applications a JOIN operations o ON o.id = a.active_operation_id
		WHERE a.id = ? AND a.deleted = 0
		AND (a.last_successful_revision IS NULL OR a.last_successful_revision = '')
		AND o.type = 'create' AND o.state = 'needs_attention'`, appID).Scan(&opID, &revisionID, &current, &blocked.action, &blocked.state, &blocked.created)
	if errors.Is(err, sql.ErrNoRows) {
		return nil // The ordinary version/active-operation guard decides the error.
	}
	if err != nil {
		return err
	}
	if current != version {
		return platform.Errorf(platform.CodeVersionConflict, "application version has changed")
	}
	message := "administrator requested removal of the blocked first deployment"
	if _, err := tx.ExecContext(ctx, `UPDATE operations SET state = 'failed', stage = 'removal_requested', recovery_outcome = ?, updated_at = ? WHERE id = ?`, message, now, opID); err != nil {
		return err
	}
	if _, err := tx.ExecContext(ctx, `UPDATE revisions SET result = 'failed' WHERE id = ?`, revisionID); err != nil {
		return err
	}
	if _, err := tx.ExecContext(ctx, `INSERT INTO operation_events (operation_id, at, stage, message) VALUES (?, ?, 'removal_requested', ?)`, opID, now, message); err != nil {
		return err
	}
	_, err = tx.ExecContext(ctx, `UPDATE applications SET active_operation_id = NULL WHERE id = ? AND active_operation_id = ?`, appID, opID)
	return err
}

func (s *Store) nowString() string { return formatTime(s.db.now()) }

func lookupIdempotent(ctx context.Context, tx *sql.Tx, key, reqHash string) (platform.AcceptResult, bool, error) {
	var appID, opID, storedHash, state string
	err := tx.QueryRowContext(ctx,
		`SELECT app_id, id, request_hash, state FROM operations WHERE idempotency_key = ?`,
		key).Scan(&appID, &opID, &storedHash, &state)
	if errors.Is(err, sql.ErrNoRows) {
		return platform.AcceptResult{}, false, nil
	}
	if err != nil {
		return platform.AcceptResult{}, false, err
	}
	if storedHash != reqHash {
		return platform.AcceptResult{}, false, platform.Errorf(platform.CodeIdempotencyConflict,
			"idempotency key reused with a different request body")
	}
	return platform.AcceptResult{
		ApplicationID: appID,
		OperationID:   opID,
		State:         platform.OperationState(state),
		Deduplicated:  true,
	}, true, nil
}

func insertApplication(ctx context.Context, tx *sql.Tx, app platform.Application, now string) error {
	_, err := tx.ExecContext(ctx,
		`INSERT INTO applications (id, name, version, deleted, created_at, updated_at)
		 VALUES (?, ?, 1, 0, ?, ?)`,
		app.ID, app.Name, now, now)
	if err != nil {
		// A UNIQUE violation on name is a client conflict, not a server fault.
		if isUniqueViolation(err) {
			return platform.FieldErrorf(platform.CodeConflict, "name",
				"an application named %q already exists", app.Name)
		}
		return fmt.Errorf("insert application: %w", err)
	}
	return nil
}

// guardExistingApplication enforces the version (412) and active-operation (409)
// invariants and bumps the version, all within the caller's transaction. The
// single guarded UPDATE is the atomic lock: if its WHERE clause does not match,
// exactly one of the two preconditions failed, and a follow-up read distinguishes
// which so the correct status is returned.
func guardExistingApplication(ctx context.Context, tx *sql.Tx, appID string, expectVersion int64) error {
	res, err := tx.ExecContext(ctx,
		`UPDATE applications SET version = version + 1
		 WHERE id = ? AND version = ? AND active_operation_id IS NULL AND deleted = 0`,
		appID, expectVersion)
	if err != nil {
		return fmt.Errorf("guard application: %w", err)
	}
	affected, err := res.RowsAffected()
	if err != nil {
		return err
	}
	if affected == 1 {
		return nil
	}
	// Distinguish missing / stale version / active operation for an accurate code.
	var version int64
	var activeOp sql.NullString
	var deleted int
	err = tx.QueryRowContext(ctx,
		`SELECT version, active_operation_id, deleted FROM applications WHERE id = ?`, appID).
		Scan(&version, &activeOp, &deleted)
	if errors.Is(err, sql.ErrNoRows) {
		return platform.Errorf(platform.CodeNotFound, "application %q not found", appID)
	}
	if err != nil {
		return err
	}
	if deleted != 0 {
		return platform.Errorf(platform.CodeNotFound, "application %q is deleted", appID)
	}
	if activeOp.Valid && activeOp.String != "" {
		return platform.Errorf(platform.CodeConflict,
			"application %q has an active operation", appID)
	}
	return platform.Errorf(platform.CodeVersionConflict,
		"application %q was modified concurrently (expected version %d, found %d)",
		appID, expectVersion, version)
}

func insertRevision(ctx context.Context, tx *sql.Tx, rev platform.Revision, now string) error {
	if rev.Frozen == nil {
		_, err := tx.ExecContext(ctx,
			`INSERT INTO revisions (id, app_id, number, spec_json, frozen, result, actor, created_at)
			 VALUES (?, ?, ?, ?, 0, 'pending', ?, ?)`,
			rev.ID, rev.AppID, rev.Number, mustJSON(rev.Spec), rev.Actor, now)
		if err != nil {
			return fmt.Errorf("insert revision: %w", err)
		}
		return nil
	}

	// Insert with frozen fields pre-populated (e.g. for rollback, which reuses a
	// prior revision's already-resolved digest and skips re-inspection).
	secretsJSON := "null"
	if len(rev.Frozen.SecretVersions) > 0 {
		b, _ := json.Marshal(rev.Frozen.SecretVersions)
		secretsJSON = string(b)
	}
	frozenAt := formatTime(rev.Frozen.FrozenAt)
	_, err := tx.ExecContext(ctx,
		`INSERT INTO revisions
		 (id, app_id, number, spec_json, frozen, image_digest, chart_version,
		  chart_artifact_digest, secret_versions_json, values_hash, frozen_at,
		  restart_token, storage_identity_json, result, actor, created_at)
		 VALUES (?, ?, ?, ?, 1, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)`,
		rev.ID, rev.AppID, rev.Number, mustJSON(rev.Spec),
		rev.Frozen.ImageDigest, rev.Frozen.ChartVersion, rev.Frozen.ChartArtifactDigest,
		secretsJSON, rev.Frozen.ValuesHash, frozenAt, rev.Frozen.RestartToken, mustJSON(rev.Frozen.Storage),
		rev.Actor, now)
	if err != nil {
		return fmt.Errorf("insert frozen revision: %w", err)
	}
	return nil
}

func insertOperation(ctx context.Context, tx *sql.Tx, req platform.AcceptRequest, now string) error {
	op := req.Operation()
	var idemKey any
	if req.IdempotencyKey != "" {
		idemKey = req.IdempotencyKey
	}
	_, err := tx.ExecContext(ctx,
		`INSERT INTO operations
		 (id, app_id, type, source_revision, target_revision, state, stage,
		  idempotency_key, request_hash, recovery_outcome, created_at, updated_at)
		 VALUES (?, ?, ?, ?, ?, ?, '', ?, ?, '', ?, ?)`,
		op.ID, op.AppID, string(op.Type), nullIfEmpty(op.SourceRevision), op.TargetRevision,
		string(platform.OperationQueued), idemKey, req.RequestHash, now, now)
	if err != nil {
		if isUniqueViolation(err) {
			// Concurrent submission with the same key raced us; report conflict.
			return platform.Errorf(platform.CodeIdempotencyConflict,
				"a concurrent request used the same idempotency key")
		}
		return fmt.Errorf("insert operation: %w", err)
	}
	return nil
}

func insertFirstEvent(ctx context.Context, tx *sql.Tx, req platform.AcceptRequest, now string) error {
	_, err := tx.ExecContext(ctx,
		`INSERT INTO operation_events (operation_id, at, stage, message, request_id)
		 VALUES (?, ?, 'queued', 'operation accepted', ?)`,
		req.Operation().ID, now, req.RequestID)
	if err != nil {
		return fmt.Errorf("insert first event: %w", err)
	}
	return nil
}

func insertAudit(ctx context.Context, tx *sql.Tx, req platform.AcceptRequest, now string) error {
	_, err := tx.ExecContext(ctx,
		`INSERT INTO audit_events (actor, action, target, at, outcome, request_id, operation_id)
		 VALUES (?, ?, ?, ?, 'accepted', ?, ?)`,
		req.Actor, "operation."+string(req.Type), req.Application.ID, now, req.RequestID, req.Operation().ID)
	if err != nil {
		return fmt.Errorf("insert audit: %w", err)
	}
	return nil
}

func nullIfEmpty(s string) any {
	if s == "" {
		return nil
	}
	return s
}
