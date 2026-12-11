ALTER TABLE volumes ADD COLUMN version INTEGER NOT NULL DEFAULT 1;

CREATE TABLE volume_associations (
    volume_id TEXT NOT NULL REFERENCES volumes(id),
    app_id TEXT NOT NULL REFERENCES applications(id),
    PRIMARY KEY (volume_id, app_id)
);
INSERT OR IGNORE INTO volume_associations SELECT id, app_id FROM volumes WHERE app_id IS NOT NULL;
INSERT OR IGNORE INTO volume_associations SELECT id, former_app_id FROM volumes WHERE former_app_id <> '';

CREATE TABLE volume_deletions (
    volume_id TEXT PRIMARY KEY REFERENCES volumes(id),
    request_version INTEGER NOT NULL,
    submitted INTEGER NOT NULL DEFAULT 0,
    message TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
