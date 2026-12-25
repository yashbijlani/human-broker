-- 0027_saved_searches: saved searches table.
CREATE TABLE IF NOT EXISTS public.saved_searches (
    id UUID PRIMARY KEY,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    user_id UUID NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
    name VARCHAR(120) NOT NULL DEFAULT '',
    query_text TEXT NOT NULL DEFAULT '',
    criteria JSONB NOT NULL DEFAULT '{}'::jsonb,
    intent_kind VARCHAR(24) NOT NULL DEFAULT 'peer',
    last_result_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
    last_run_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS ix_saved_searches_user_id ON public.saved_searches (user_id);
