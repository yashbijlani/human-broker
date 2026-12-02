-- Discovery full-text index that the ORM query can actually use.
-- The expression index could never match a parameterised `to_tsvector(...)`, so searches
-- fell back to a sequential scan. Mirrors Alembic revision 0007_profile_search_vector.
-- Safe to re-run.

ALTER TABLE public.profiles
ADD COLUMN IF NOT EXISTS search_vector tsvector
GENERATED ALWAYS AS (
    to_tsvector('simple', coalesce(headline, '') || ' ' || coalesce(profile_markdown, ''))
) STORED;

CREATE INDEX IF NOT EXISTS ix_profiles_search_vector
ON public.profiles USING gin (search_vector);

DROP INDEX IF EXISTS public.ix_profiles_fts;

CREATE INDEX IF NOT EXISTS ix_ai_invocations_user_created
ON public.ai_invocations (user_id, created_at);
