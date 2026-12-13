-- Additive hybrid-auth migration. The same DDL is present in schema.sql for new installs.
ALTER TABLE users ALTER COLUMN entra_object_id DROP NOT NULL;
ALTER TABLE users ALTER COLUMN entra_tenant_id DROP NOT NULL;

CREATE TABLE IF NOT EXISTS auth_identities (
    identity_id UUID PRIMARY KEY,
    provider VARCHAR(20) NOT NULL CHECK (provider IN ('entra', 'custom')),
    subject TEXT NOT NULL,
    user_id UUID NOT NULL REFERENCES users(user_id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (provider, subject),
    UNIQUE (provider, user_id)
);
CREATE INDEX IF NOT EXISTS idx_auth_identities_user ON auth_identities(user_id);
CREATE TABLE IF NOT EXISTS custom_credentials (
    user_id UUID PRIMARY KEY REFERENCES users(user_id),
    email_normalized TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    password_changed_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS refresh_tokens (
    token_id UUID PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES users(user_id),
    token_hash CHAR(64) NOT NULL UNIQUE,
    expires_at TIMESTAMPTZ NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    revoked_at TIMESTAMPTZ,
    replaced_by UUID REFERENCES refresh_tokens(token_id)
);
CREATE INDEX IF NOT EXISTS idx_refresh_tokens_user ON refresh_tokens(user_id);
CREATE TABLE IF NOT EXISTS account_tokens (
    token_hash CHAR(64) PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES users(user_id),
    purpose VARCHAR(24) NOT NULL CHECK (purpose IN ('activation', 'password_reset')),
    expires_at TIMESTAMPTZ NOT NULL,
    consumed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS revoked_access_tokens (
    jti UUID PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES users(user_id),
    expires_at TIMESTAMPTZ NOT NULL,
    revoked_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS auth_login_attempts (
    key_hash CHAR(64) PRIMARY KEY,
    window_started_at TIMESTAMPTZ NOT NULL,
    failures INTEGER NOT NULL DEFAULT 0,
    blocked_until TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS auth_action_limits (
    key_hash CHAR(64) PRIMARY KEY,
    last_requested_at TIMESTAMPTZ NOT NULL
);
