ALTER TABLE users ADD COLUMN IF NOT EXISTS date_of_birth DATE;
ALTER TABLE users ADD COLUMN IF NOT EXISTS adult_attested_at TIMESTAMPTZ;
ALTER TABLE users ADD COLUMN IF NOT EXISTS email_verified_at TIMESTAMPTZ;

ALTER TABLE reports ADD COLUMN IF NOT EXISTS message_id UUID
    REFERENCES conversation_messages(id) ON DELETE SET NULL;
ALTER TABLE reports ADD COLUMN IF NOT EXISTS body_snapshot TEXT NOT NULL DEFAULT '';

CREATE TABLE IF NOT EXISTS email_tokens (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    purpose VARCHAR(20) NOT NULL,
    token_hash VARCHAR(64) NOT NULL UNIQUE,
    expires_at TIMESTAMPTZ NOT NULL,
    used_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_email_tokens_user_id ON email_tokens (user_id);
CREATE INDEX IF NOT EXISTS ix_email_tokens_purpose ON email_tokens (purpose);
