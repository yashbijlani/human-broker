-- Human-to-human threads, created only by an accepted introduction.
CREATE TABLE IF NOT EXISTS conversations (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    request_id UUID NOT NULL UNIQUE REFERENCES introduction_requests(id) ON DELETE CASCADE,
    user_a_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    user_b_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    last_message_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_conversations_user_a_id ON conversations (user_a_id);
CREATE INDEX IF NOT EXISTS ix_conversations_user_b_id ON conversations (user_b_id);
CREATE INDEX IF NOT EXISTS ix_conversations_last_message_at ON conversations (last_message_at);

CREATE TABLE IF NOT EXISTS conversation_messages (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    conversation_id UUID NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    sender_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    body TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    seen_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS ix_conversation_messages_conversation_id
    ON conversation_messages (conversation_id);
CREATE INDEX IF NOT EXISTS ix_conversation_messages_sender_id
    ON conversation_messages (sender_id);
CREATE INDEX IF NOT EXISTS ix_conversation_messages_created_at
    ON conversation_messages (created_at);

-- Defense in depth, mirroring the policy posture in migration 0008.
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_namespace WHERE nspname = 'auth') THEN
        ALTER TABLE conversations ENABLE ROW LEVEL SECURITY;
        ALTER TABLE conversation_messages ENABLE ROW LEVEL SECURITY;
    END IF;
END $$;
