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
