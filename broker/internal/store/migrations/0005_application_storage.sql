-- Existing placeholder rows are preserved. Application reservations are unique;
-- detachment occurs only after the worker verifies absence of consumers.
ALTER TABLE volumes ADD COLUMN pvc_uid TEXT NOT NULL DEFAULT '';
ALTER TABLE volumes ADD COLUMN pv_name TEXT NOT NULL DEFAULT '';
ALTER TABLE volumes ADD COLUMN pv_uid TEXT NOT NULL DEFAULT '';
ALTER TABLE volumes ADD COLUMN storage_class TEXT NOT NULL DEFAULT 'local-path';
ALTER TABLE volumes ADD COLUMN mount_path TEXT NOT NULL DEFAULT '';
ALTER TABLE volumes ADD COLUMN former_app_id TEXT NOT NULL DEFAULT '';
ALTER TABLE volumes ADD COLUMN creation_nonce TEXT NOT NULL DEFAULT '';
ALTER TABLE volumes ADD COLUMN state TEXT NOT NULL DEFAULT 'reserved';
ALTER TABLE volumes ADD COLUMN observed_at TEXT NOT NULL DEFAULT '';
CREATE UNIQUE INDEX volumes_active_app_idx ON volumes(app_id) WHERE app_id IS NOT NULL AND deleted = 0;
CREATE UNIQUE INDEX volumes_claim_idx ON volumes(pvc_name);
ALTER TABLE revisions ADD COLUMN storage_identity_json TEXT;
