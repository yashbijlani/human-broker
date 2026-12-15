-- 0022_search_audit (P0.3): search_events + profile_impressions, deny-by-default RLS.
CREATE TABLE IF NOT EXISTS public.search_events (
    id UUID PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
    intent_kind VARCHAR(24) NOT NULL DEFAULT 'peer',
    hiring_direction VARCHAR(24) NOT NULL DEFAULT '',
    query_hash VARCHAR(64) NOT NULL,
    result_count INTEGER NOT NULL DEFAULT 0,
    result_user_ids JSONB NOT NULL DEFAULT '[]',
    latency_ms INTEGER NOT NULL DEFAULT 0,
    llm_calls INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_search_events_user_created
    ON public.search_events (user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_search_events_user_id ON public.search_events (user_id);
CREATE INDEX IF NOT EXISTS ix_search_events_created_at ON public.search_events (created_at);

CREATE TABLE IF NOT EXISTS public.profile_impressions (
    id UUID PRIMARY KEY,
    viewer_id UUID NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
    profile_user_id UUID NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
    search_event_id UUID REFERENCES public.search_events(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_impressions_profile_created
    ON public.profile_impressions (profile_user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_profile_impressions_viewer_id ON public.profile_impressions (viewer_id);
CREATE INDEX IF NOT EXISTS ix_profile_impressions_profile_user_id ON public.profile_impressions (profile_user_id);
CREATE INDEX IF NOT EXISTS ix_profile_impressions_search_event_id ON public.profile_impressions (search_event_id);
CREATE INDEX IF NOT EXISTS ix_profile_impressions_created_at ON public.profile_impressions (created_at);

ALTER TABLE public.search_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.profile_impressions ENABLE ROW LEVEL SECURITY;
