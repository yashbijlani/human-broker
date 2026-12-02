-- Supabase identity keying, deletion tombstones, and RLS parity.
-- Mirrors Alembic revision 0008_security_hardening. Safe to re-run.

ALTER TABLE public.users ADD COLUMN IF NOT EXISTS auth_subject VARCHAR(128);

CREATE UNIQUE INDEX IF NOT EXISTS ix_users_auth_subject
ON public.users (auth_subject);

CREATE TABLE IF NOT EXISTS public.deleted_identities (
    subject VARCHAR(128) PRIMARY KEY,
    email_hash VARCHAR(64) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ix_deleted_identities_email_hash
ON public.deleted_identities (email_hash);

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ck_agent_messages_role') THEN
        ALTER TABLE public.agent_messages
            ADD CONSTRAINT ck_agent_messages_role
            CHECK (role IN ('user', 'assistant', 'system')) NOT VALID;
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'ck_introduction_requests_status'
    ) THEN
        ALTER TABLE public.introduction_requests
            ADD CONSTRAINT ck_introduction_requests_status
            CHECK (status IN ('pending', 'accepted', 'declined')) NOT VALID;
    END IF;
END
$$;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_namespace WHERE nspname = 'auth') THEN
        ALTER TABLE public.users ENABLE ROW LEVEL SECURITY;
        DROP POLICY IF EXISTS users_self_policy ON public.users;
        CREATE POLICY users_self_policy ON public.users FOR ALL USING (auth.uid() = id);

        ALTER TABLE public.profiles ENABLE ROW LEVEL SECURITY;
        DROP POLICY IF EXISTS profiles_owner_policy ON public.profiles;
        CREATE POLICY profiles_owner_policy ON public.profiles FOR ALL USING (auth.uid() = user_id);

        ALTER TABLE public.agent_messages ENABLE ROW LEVEL SECURITY;
        DROP POLICY IF EXISTS messages_owner_policy ON public.agent_messages;
        CREATE POLICY messages_owner_policy ON public.agent_messages FOR ALL USING (auth.uid() = user_id);

        ALTER TABLE public.pending_outreaches ENABLE ROW LEVEL SECURITY;
        DROP POLICY IF EXISTS pending_outreaches_owner_policy ON public.pending_outreaches;
        CREATE POLICY pending_outreaches_owner_policy ON public.pending_outreaches FOR ALL USING (auth.uid() = user_id);

        ALTER TABLE public.introduction_requests ENABLE ROW LEVEL SECURITY;
        DROP POLICY IF EXISTS intro_requests_participant_policy ON public.introduction_requests;
        CREATE POLICY intro_requests_participant_policy ON public.introduction_requests
            FOR SELECT USING (auth.uid() = sender_id OR auth.uid() = recipient_id);

        ALTER TABLE public.idempotency_keys ENABLE ROW LEVEL SECURITY;
        DROP POLICY IF EXISTS idempotency_owner_policy ON public.idempotency_keys;
        CREATE POLICY idempotency_owner_policy ON public.idempotency_keys FOR ALL USING (auth.uid() = user_id);

        ALTER TABLE public.blocks ENABLE ROW LEVEL SECURITY;
        DROP POLICY IF EXISTS blocks_owner_policy ON public.blocks;
        CREATE POLICY blocks_owner_policy ON public.blocks FOR ALL USING (auth.uid() = blocker_id);

        ALTER TABLE public.reports ENABLE ROW LEVEL SECURITY;
        DROP POLICY IF EXISTS reports_reporter_policy ON public.reports;
        CREATE POLICY reports_reporter_policy ON public.reports FOR ALL USING (auth.uid() = reporter_id);

        ALTER TABLE public.ai_invocations ENABLE ROW LEVEL SECURITY;
        DROP POLICY IF EXISTS ai_invocations_owner_policy ON public.ai_invocations;
        CREATE POLICY ai_invocations_owner_policy ON public.ai_invocations
            FOR SELECT USING (auth.uid() = user_id);

        IF to_regclass('public.profile_embeddings') IS NOT NULL THEN
            ALTER TABLE public.profile_embeddings ENABLE ROW LEVEL SECURITY;
            DROP POLICY IF EXISTS profile_embeddings_owner_policy ON public.profile_embeddings;
            CREATE POLICY profile_embeddings_owner_policy ON public.profile_embeddings
                FOR SELECT USING (auth.uid() = user_id);
        END IF;

        -- Tombstones are server-side bookkeeping: RLS on, deliberately no policy.
        ALTER TABLE public.deleted_identities ENABLE ROW LEVEL SECURITY;
    END IF;
END
$$;
