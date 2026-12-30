-- 0030_usage_counters: atomic per-user quota counters, deny-by-default RLS.
CREATE TABLE IF NOT EXISTS public.usage_counters (
    user_id UUID PRIMARY KEY REFERENCES public.users(id) ON DELETE CASCADE,
    day_start TIMESTAMPTZ NOT NULL DEFAULT now(),
    month_start TIMESTAMPTZ NOT NULL DEFAULT now(),
    searches_used INTEGER NOT NULL DEFAULT 0,
    intros_used INTEGER NOT NULL DEFAULT 0,
    calls_used INTEGER NOT NULL DEFAULT 0,
    daily_tokens_used INTEGER NOT NULL DEFAULT 0,
    monthly_tokens_used INTEGER NOT NULL DEFAULT 0,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
ALTER TABLE public.usage_counters ENABLE ROW LEVEL SECURITY;
