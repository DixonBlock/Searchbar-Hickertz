CREATE TABLE IF NOT EXISTS app_credentials (
    notion_id uuid PRIMARY KEY,
    salt bytea,
    password_hash bytea,
    failures smallint NOT NULL DEFAULT 0 CHECK (failures BETWEEN 0 AND 5),
    lock_pending boolean NOT NULL DEFAULT false,
    reset_hash bytea UNIQUE,
    reset_email text,
    reset_expires timestamptz,
    CHECK ((salt IS NULL) = (password_hash IS NULL)),
    CHECK ((reset_hash IS NULL) = (reset_expires IS NULL)),
    CHECK ((reset_hash IS NULL) = (reset_email IS NULL))
);

CREATE TABLE IF NOT EXISTS app_sessions (
    token_hash bytea PRIMARY KEY,
    notion_id uuid NOT NULL REFERENCES app_credentials(notion_id) ON DELETE CASCADE,
    expires_at timestamptz NOT NULL,
    presence_until timestamptz NOT NULL
);

CREATE INDEX IF NOT EXISTS app_sessions_account_idx ON app_sessions (notion_id);

ALTER TABLE app_sessions ADD COLUMN IF NOT EXISTS presence_until
    timestamptz NOT NULL DEFAULT now();
