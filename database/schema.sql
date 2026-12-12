-- ============================================================
-- CONVERSATIONS
-- ============================================================

CREATE TABLE IF NOT EXISTS conversations (

    conversation_id UUID PRIMARY KEY,

    user_id UUID NOT NULL
        REFERENCES users(user_id),

    title VARCHAR(200) NOT NULL
        DEFAULT 'New Conversation',

    is_active BOOLEAN NOT NULL
        DEFAULT TRUE,

    created_at TIMESTAMPTZ NOT NULL
        DEFAULT CURRENT_TIMESTAMP,

    updated_at TIMESTAMPTZ NOT NULL
        DEFAULT CURRENT_TIMESTAMP
);


CREATE INDEX IF NOT EXISTS idx_conversations_user
ON conversations(user_id);


CREATE INDEX IF NOT EXISTS idx_conversations_updated
ON conversations(updated_at DESC);


-- ============================================================
-- CONVERSATION MESSAGES
-- ============================================================

CREATE TABLE IF NOT EXISTS conversation_messages (

    message_id UUID PRIMARY KEY,

    conversation_id UUID NOT NULL
        REFERENCES conversations(conversation_id),

    role VARCHAR(20) NOT NULL
        CHECK (role IN ('user', 'assistant')),

    content TEXT NOT NULL,

    source_chunk_ids UUID[] NOT NULL
        DEFAULT '{}',

    created_at TIMESTAMPTZ NOT NULL
        DEFAULT CURRENT_TIMESTAMP
);


CREATE INDEX IF NOT EXISTS idx_messages_conversation
ON conversation_messages(
    conversation_id,
    created_at DESC
);