CREATE TABLE machine_tokens (
    id          TEXT PRIMARY KEY,
    token_hash  BLOB NOT NULL UNIQUE CHECK(length(token_hash) = 32),
    label       TEXT NOT NULL,
    app_id      TEXT NOT NULL REFERENCES applications(id) ON DELETE RESTRICT,
    repository  TEXT NOT NULL,
    scope       TEXT NOT NULL CHECK(scope IN ('read', 'deploy')),
    issued_by   TEXT NOT NULL REFERENCES administrators(id) ON DELETE RESTRICT,
    created_at  TEXT NOT NULL,
    expires_at  TEXT NOT NULL,
    revoked_at  TEXT
);
