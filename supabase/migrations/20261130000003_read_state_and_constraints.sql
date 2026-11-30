-- Read-state columns, pending-pair uniqueness, and full-text prefilter index.
-- Mirrors Alembic revision 0004_read_state_and_constraints. Safe to re-run.

ALTER TABLE public.users ADD COLUMN IF NOT EXISTS incoming_seen_at TIMESTAMPTZ;
ALTER TABLE public.users ADD COLUMN IF NOT EXISTS outgoing_seen_at TIMESTAMPTZ;

UPDATE public.introduction_requests r
SET status = 'declined'
WHERE r.status = 'pending'
  AND r.id NOT IN (
      SELECT DISTINCT ON (sender_id, recipient_id) id
      FROM public.introduction_requests
      WHERE status = 'pending'
      ORDER BY sender_id, recipient_id, created_at ASC
  );

CREATE UNIQUE INDEX IF NOT EXISTS uq_pending_intro_pair
ON public.introduction_requests (sender_id, recipient_id)
WHERE status = 'pending';

CREATE INDEX IF NOT EXISTS ix_profiles_fts
ON public.profiles
USING gin (to_tsvector('simple', headline || ' ' || profile_markdown));
