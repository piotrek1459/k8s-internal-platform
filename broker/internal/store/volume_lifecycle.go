package store

import (
	"context"
	"database/sql"
	"errors"

	"k8s-internal-platform/broker/internal/platform"
)

var _ platform.VolumeLifecycleStore = (*Store)(nil)

func (s *Store) volumeHistory(ctx context.Context, id string) ([]string, error) {
	rows, err := s.db.sql.QueryContext(ctx, `SELECT app_id FROM volume_associations WHERE volume_id=? ORDER BY app_id`, id)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	ids := []string{}
	for rows.Next() {
		var id string
		if err := rows.Scan(&id); err != nil {
			return nil, err
		}
		ids = append(ids, id)
	}
	return ids, rows.Err()
}

func (s *Store) ListVolumes(ctx context.Context) ([]platform.Volume, error) {
	rows, err := s.db.sql.QueryContext(ctx, `SELECT `+volumeColumns+` FROM volumes ORDER BY created_at,id`)
	if err != nil {
		return nil, err
	}
	items := []platform.Volume{}
	for rows.Next() {
		v, err := scanVolume(rows)
		if err != nil {
			rows.Close()
			return nil, err
		}
		items = append(items, v)
	}
	err = rows.Err()
	rows.Close()
	if err != nil {
		return nil, err
	}
	for i := range items {
		items[i].ApplicationHistory, err = s.volumeHistory(ctx, items[i].ID)
		if err != nil {
			return nil, err
		}
	}
	return items, nil
}

// The durable reservation is the deletion work record. It prevents reattachment
// even if the request, process or Kubernetes response is lost.
func (s *Store) BeginVolumeDeletion(ctx context.Context, id string, version int64, confirmation, actor, requestID string) (platform.Volume, error) {
	if confirmation != id || version < 1 {
		return platform.Volume{}, platform.FieldErrorf(platform.CodeInvalidInput, "confirmation", "the volume ID and current version are required")
	}
	tx, err := s.db.sql.BeginTx(ctx, nil)
	if err != nil {
		return platform.Volume{}, err
	}
	defer tx.Rollback()
	v, err := scanVolume(tx.QueryRowContext(ctx, `SELECT `+volumeColumns+` FROM volumes WHERE id=?`, id))
	if err != nil {
		return v, notFound(err, "volume", id)
	}
	var original int64
	err = tx.QueryRowContext(ctx, `SELECT request_version FROM volume_deletions WHERE volume_id=?`, id).Scan(&original)
	if err != nil && !errors.Is(err, sql.ErrNoRows) {
		return v, err
	}
	if version != v.Version && !(err == nil && version == original) {
		return v, platform.Errorf(platform.CodeVersionConflict, "volume version has changed")
	}
	if v.State == "deleted" || v.State == "deleting" {
		_ = tx.Rollback()
		return s.GetVolume(ctx, id)
	}
	if v.AppID != "" || (v.State != "retained" && v.State != "deletion_blocked") {
		return v, platform.Errorf(platform.CodeConflict, "volume is still associated with an application")
	}
	var live int
	if err := tx.QueryRowContext(ctx, `SELECT COUNT(*) FROM volume_associations a JOIN applications p ON p.id=a.app_id WHERE a.volume_id=? AND p.deleted=0`, id).Scan(&live); err != nil {
		return v, err
	}
	if live != 0 {
		return v, platform.Errorf(platform.CodeConflict, "volume has a live application reference")
	}
	now := s.nowString()
	if _, err = tx.ExecContext(ctx, `INSERT INTO volume_deletions(volume_id,request_version,created_at,updated_at) VALUES(?,?,?,?)
   ON CONFLICT(volume_id) DO UPDATE SET message='',updated_at=excluded.updated_at`, id, version, now, now); err != nil {
		return v, err
	}
	if _, err = tx.ExecContext(ctx, `UPDATE volumes SET state='deleting',version=version+1 WHERE id=?`, id); err != nil {
		return v, err
	}
	if _, err = tx.ExecContext(ctx, `INSERT INTO audit_events(actor,action,target,at,outcome,request_id) VALUES(?,'volume.delete',?,?,'accepted',?)`, actor, id, now, requestID); err != nil {
		return v, err
	}
	if err = tx.Commit(); err != nil {
		return v, err
	}
	return s.GetVolume(ctx, id)
}

func (s *Store) MarkVolumeDeletionSubmitted(ctx context.Context, id string) error {
	res, err := s.db.sql.ExecContext(ctx, `UPDATE volume_deletions SET submitted=1,updated_at=? WHERE volume_id=? AND EXISTS(SELECT 1 FROM volumes WHERE id=? AND state='deleting' AND app_id IS NULL)`, s.nowString(), id, id)
	if err != nil {
		return err
	}
	n, _ := res.RowsAffected()
	if n != 1 {
		return platform.Errorf(platform.CodeConflict, "volume deletion reservation changed")
	}
	return nil
}

func (s *Store) RecordVolumeDeletion(ctx context.Context, id, state, message string) error {
	if state != "deleted" && state != "deletion_blocked" && state != "deleting" {
		return platform.Errorf(platform.CodeInvalidInput, "invalid deletion state")
	}
	tx, err := s.db.sql.BeginTx(ctx, nil)
	if err != nil {
		return err
	}
	defer tx.Rollback()
	// No foreign error body or path is persisted by the caller.
	res, err := tx.ExecContext(ctx, `UPDATE volumes SET state=?,deleted=CASE WHEN ?='deleted' THEN 1 ELSE 0 END,version=version+CASE WHEN state<>? THEN 1 ELSE 0 END WHERE id=? AND app_id IS NULL AND state='deleting'`, state, state, state, id)
	if err != nil {
		return err
	}
	n, _ := res.RowsAffected()
	if n != 1 {
		return platform.Errorf(platform.CodeConflict, "volume deletion state changed")
	}
	if _, err = tx.ExecContext(ctx, `UPDATE volume_deletions SET message=?,updated_at=? WHERE volume_id=?`, message, s.nowString(), id); err != nil {
		return err
	}
	if state == "deleted" {
		if _, err = tx.ExecContext(ctx, `INSERT INTO audit_events(actor,action,target,at,outcome) VALUES('system','volume.delete',?,?,'succeeded')`, id, s.nowString()); err != nil {
			return err
		}
	}
	return tx.Commit()
}
