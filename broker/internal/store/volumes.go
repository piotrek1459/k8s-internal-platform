package store

import (
	"context"
	"database/sql"
	"errors"

	"k8s-internal-platform/broker/internal/platform"
)

var _ platform.VolumeStore = (*Store)(nil)

func reserveApplicationVolume(ctx context.Context, tx *sql.Tx, req platform.AcceptRequest, now string) error {
	if req.Type == platform.OperationDelete {
		return nil
	}
	storage := req.Revision.Spec.Storage
	if storage != nil && (req.Revision.Spec.Replicas < 0 || req.Revision.Spec.Replicas > 1) {
		return platform.FieldErrorf(platform.CodeInvalidInput, "replicas", "persistent applications support only zero or one replica")
	}
	if req.IsNewApp && storage != nil {
		v := req.Volume
		if v == nil || v.ID == "" || v.ID != storage.VolumeID || v.AppID != req.Application.ID || v.CreationNonce == "" ||
			v.PVCName != platform.VolumeClaimName(v.ID) || v.StorageClass != platform.ApplicationStorageClass || v.RequestedSize != storage.Size || v.MountPath != storage.MountPath {
			return platform.Errorf(platform.CodeInvalidInput, "application storage reservation is invalid")
		}
		_, err := tx.ExecContext(ctx, `INSERT INTO volumes
			(id,pvc_name,requested_size,app_id,retained,deleted,created_at,storage_class,mount_path,creation_nonce,state)
			VALUES(?,?,?,?,1,0,?,?,?,?,'reserved')`, v.ID, v.PVCName, v.RequestedSize, v.AppID, now, v.StorageClass, v.MountPath, v.CreationNonce)
		return err
	}
	var id, size, mount string
	err := tx.QueryRowContext(ctx, `SELECT id,requested_size,mount_path FROM volumes WHERE app_id=? AND deleted=0`, req.Application.ID).Scan(&id, &size, &mount)
	if errors.Is(err, sql.ErrNoRows) {
		if storage != nil {
			return platform.Errorf(platform.CodeConflict, "application volume is not reserved")
		}
		return nil
	}
	if err != nil {
		return err
	}
	if storage == nil || storage.VolumeID != id || storage.Size != size || storage.MountPath != mount {
		return platform.FieldErrorf(platform.CodeUnsupportedSpec, "storage", "application storage cannot be removed or replaced")
	}
	return nil
}

const volumeColumns = `id,pvc_name,pvc_uid,pv_name,pv_uid,storage_class,requested_size,mount_path,app_id,former_app_id,creation_nonce,state,created_at,observed_at`

func scanVolume(row interface{ Scan(...any) error }) (platform.Volume, error) {
	var v platform.Volume
	var app sql.NullString
	var created, observed string
	err := row.Scan(&v.ID, &v.PVCName, &v.PVCUID, &v.PVName, &v.PVUID, &v.StorageClass, &v.RequestedSize, &v.MountPath, &app, &v.FormerAppID, &v.CreationNonce, &v.State, &created, &observed)
	v.AppID = app.String
	v.CreatedAt = parseTime(created)
	v.ObservedAt = parseTime(observed)
	return v, err
}

func (s *Store) GetVolume(ctx context.Context, id string) (platform.Volume, error) {
	v, err := scanVolume(s.db.sql.QueryRowContext(ctx, `SELECT `+volumeColumns+` FROM volumes WHERE id=? AND deleted=0`, id))
	return v, notFound(err, "volume", id)
}

func (s *Store) GetApplicationVolume(ctx context.Context, appID string) (platform.Volume, bool, error) {
	v, err := scanVolume(s.db.sql.QueryRowContext(ctx, `SELECT `+volumeColumns+` FROM volumes WHERE deleted=0 AND (app_id=? OR former_app_id=?)`, appID, appID))
	if errors.Is(err, sql.ErrNoRows) {
		return platform.Volume{}, false, nil
	}
	return v, err == nil, err
}

// Monotonic identity recording also handles a lost create response. Once known,
// a claim or PV UID cannot be replaced by a same-named Kubernetes object.
func (s *Store) RecordVolumeObservation(ctx context.Context, id string, o platform.ClaimObservation) error {
	if o.PVCUID == "" || (o.PVName == "") != (o.PVUID == "") {
		return platform.Errorf(platform.CodeConflict, "storage observation has incomplete identity")
	}
	state := "pending"
	if o.Phase == "Bound" {
		state = "bound"
	}
	res, err := s.db.sql.ExecContext(ctx, `UPDATE volumes SET pvc_uid=?,pv_name=?,pv_uid=?,state=CASE WHEN app_id IS NULL THEN 'retained' ELSE ? END,observed_at=?
		WHERE id=? AND deleted=0 AND (pvc_uid='' OR pvc_uid=?)
		AND (pv_name='' OR pv_name=?) AND (pv_uid='' OR pv_uid=?)`,
		o.PVCUID, o.PVName, o.PVUID, state, s.nowString(), id, o.PVCUID, o.PVName, o.PVUID)
	if err != nil {
		return err
	}
	n, _ := res.RowsAffected()
	if n != 1 {
		return platform.Errorf(platform.CodeConflict, "recorded volume identity changed; storage remains blocked")
	}
	return nil
}
