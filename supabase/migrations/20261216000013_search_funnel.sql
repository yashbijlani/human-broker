-- 20261216000013_search_funnel.sql
ALTER TABLE public.search_events ADD COLUMN IF NOT EXISTS funnel JSONB NOT NULL DEFAULT '{}'::jsonb;
