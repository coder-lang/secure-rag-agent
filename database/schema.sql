-- Initial schema for fresh installs. All statements are additive/idempotent;
-- deployment tooling must back up an existing database before migrations.
-- JSONB payloads preserve the Pydantic model without losing queryable IDs.

CREATE TABLE IF NOT EXISTS users (
    user_id UUID PRIMARY KEY,
    entra_object_id UUID NOT NULL,
    entra_tenant_id UUID NOT NULL,
    payload JSONB NOT NULL,
    UNIQUE (entra_tenant_id, entra_object_id)
);
-- Custom-auth users have no Entra subject. Existing Entra-only rows are kept.
ALTER TABLE users ALTER COLUMN entra_object_id DROP NOT NULL;
ALTER TABLE users ALTER COLUMN entra_tenant_id DROP NOT NULL;
CREATE TABLE IF NOT EXISTS roles (
    role_id UUID PRIMARY KEY,
    payload JSONB NOT NULL
);
CREATE TABLE IF NOT EXISTS user_roles (
    user_id UUID NOT NULL REFERENCES users(user_id),
    role_id UUID NOT NULL REFERENCES roles(role_id),
    PRIMARY KEY (user_id, role_id)
);

CREATE TABLE IF NOT EXISTS documents (
    document_id UUID PRIMARY KEY,
    payload JSONB NOT NULL
);
CREATE TABLE IF NOT EXISTS document_versions (
    version_id UUID PRIMARY KEY,
    document_id UUID NOT NULL REFERENCES documents(document_id),
    payload JSONB NOT NULL,
    UNIQUE (document_id, version_id)
);
CREATE TABLE IF NOT EXISTS pages (
    page_id UUID PRIMARY KEY,
    document_id UUID NOT NULL,
    version_id UUID NOT NULL,
    payload JSONB NOT NULL,
    FOREIGN KEY (document_id, version_id)
        REFERENCES document_versions(document_id, version_id),
    UNIQUE (page_id, document_id, version_id)
);
CREATE TABLE IF NOT EXISTS chunks (
    chunk_id UUID PRIMARY KEY,
    document_id UUID NOT NULL,
    version_id UUID NOT NULL,
    page_id UUID NOT NULL,
    payload JSONB NOT NULL,
    FOREIGN KEY (page_id, document_id, version_id)
        REFERENCES pages(page_id, document_id, version_id)
);
CREATE TABLE IF NOT EXISTS indexing_jobs (
    job_id UUID PRIMARY KEY,
    document_id UUID NOT NULL REFERENCES documents(document_id),
    version_id UUID NOT NULL,
    payload JSONB NOT NULL,
    FOREIGN KEY (document_id, version_id)
        REFERENCES document_versions(document_id, version_id)
);
CREATE TABLE IF NOT EXISTS permissions (
    permission_id UUID PRIMARY KEY,
    principal_type VARCHAR(20) NOT NULL,
    principal_id TEXT NOT NULL,
    payload JSONB NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_events (
    event_id UUID PRIMARY KEY,
    request_id UUID NOT NULL,
    actor_user_id UUID REFERENCES users(user_id),
    payload JSONB NOT NULL
);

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
    username_normalized TEXT NOT NULL UNIQUE,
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
CREATE TABLE IF NOT EXISTS conversations (
    conversation_id UUID PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES users(user_id),
    title VARCHAR(200) NOT NULL DEFAULT 'New Conversation',
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS conversation_messages (
    message_id UUID PRIMARY KEY,
    conversation_id UUID NOT NULL REFERENCES conversations(conversation_id),
    role VARCHAR(20) NOT NULL CHECK (role IN ('user', 'assistant')),
    content TEXT NOT NULL,
    source_chunk_ids UUID[] NOT NULL DEFAULT '{}',
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_users_entra_identity
    ON users(entra_tenant_id, entra_object_id);
CREATE INDEX IF NOT EXISTS idx_user_roles_role ON user_roles(role_id);
CREATE INDEX IF NOT EXISTS idx_pages_version ON pages(version_id);
CREATE INDEX IF NOT EXISTS idx_chunks_page ON chunks(page_id);
CREATE INDEX IF NOT EXISTS idx_chunks_document ON chunks(document_id);
CREATE INDEX IF NOT EXISTS idx_permissions_principal
    ON permissions(principal_type, principal_id);
CREATE INDEX IF NOT EXISTS idx_audit_request ON audit_events(request_id);
CREATE INDEX IF NOT EXISTS idx_conversations_user ON conversations(user_id);
CREATE INDEX IF NOT EXISTS idx_conversations_updated ON conversations(updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_messages_conversation
    ON conversation_messages(conversation_id, created_at DESC);
