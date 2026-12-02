"""Usable full-text index for discovery (generated search_vector).

The previous index was built on `to_tsvector('simple', headline || ' ' || profile_markdown)`
but the ORM sends the regconfig and the separator as bound parameters, so Postgres never
matched the expression and every search fell back to a sequential scan. A generated column
turns the predicate into a plain column comparison the GIN index can serve.

Revision ID: 0007_profile_search_vector
Revises: 0006_compat_status
Create Date: 2026-12-02
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0007_profile_search_vector"
down_revision: Union[str, None] = "0006_compat_status"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE public.profiles
        ADD COLUMN IF NOT EXISTS search_vector tsvector
        GENERATED ALWAYS AS (
            to_tsvector('simple', coalesce(headline, '') || ' ' || coalesce(profile_markdown, ''))
        ) STORED
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_profiles_search_vector "
        "ON public.profiles USING gin (search_vector)"
    )
    # Dead weight: it can never match a parameterised query and is still maintained on writes.
    op.execute("DROP INDEX IF EXISTS public.ix_profiles_fts")
    # The daily budget check counts this range on every chat turn.
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_ai_invocations_user_created "
        "ON public.ai_invocations (user_id, created_at)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS public.ix_ai_invocations_user_created")
    op.execute("DROP INDEX IF EXISTS public.ix_profiles_search_vector")
    op.execute("ALTER TABLE public.profiles DROP COLUMN IF EXISTS search_vector")
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_profiles_fts ON public.profiles "
        "USING gin (to_tsvector('simple', headline || ' ' || profile_markdown))"
    )
