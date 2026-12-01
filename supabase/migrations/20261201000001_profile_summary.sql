-- Client-safe profile summary snapshot on outgoing requests.
-- Mirrors Alembic revision 0005_profile_summary. Safe to re-run.

ALTER TABLE public.introduction_requests
ADD COLUMN IF NOT EXISTS sender_profile_summary JSONB NOT NULL DEFAULT '{}'::jsonb;
