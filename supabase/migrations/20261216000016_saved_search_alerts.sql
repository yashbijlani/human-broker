-- 0031_saved_search_alerts: alert toggle + last alert timestamp.
ALTER TABLE public.saved_searches
ADD COLUMN IF NOT EXISTS alerts_enabled BOOLEAN NOT NULL DEFAULT true;
ALTER TABLE public.saved_searches
ADD COLUMN IF NOT EXISTS last_alerted_at TIMESTAMPTZ;
