"""Enable RLS on saved_searches (deny-by-default for PostgREST anon/authenticated).

Migration 0027 created the table without RLS; Supabase's default table grants gave
anon full read/write through PostgREST. The API connects as table owner and bypasses
RLS, so enabling it with no policies closes the public path without affecting the app.

Revision ID: 0029_saved_searches_rls
Revises: 0028_search_funnel
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0029_saved_searches_rls"
down_revision: Union[str, None] = "0028_search_funnel"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        DO $$
        BEGIN
            IF to_regclass('public.saved_searches') IS NOT NULL THEN
                ALTER TABLE public.saved_searches ENABLE ROW LEVEL SECURITY;
            END IF;
        END
        $$;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DO $$
        BEGIN
            IF to_regclass('public.saved_searches') IS NOT NULL THEN
                ALTER TABLE public.saved_searches DISABLE ROW LEVEL SECURITY;
            END IF;
        END
        $$;
        """
    )
