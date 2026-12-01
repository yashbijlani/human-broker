-- Provisional compatibility while a recipient's agent evaluates asynchronously.
-- Mirrors Alembic revision 0006_compat_status. Safe to re-run.

ALTER TABLE public.introduction_requests
ADD COLUMN IF NOT EXISTS compatibility_status VARCHAR(20) NOT NULL DEFAULT 'evaluated';
