"""Saved searches table.

Revision ID: 0027_saved_searches
Revises: 0026_typed_profile
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0027_saved_searches"
down_revision: Union[str, None] = "0026_typed_profile"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS public.saved_searches (
            id UUID PRIMARY KEY,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            user_id UUID NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
            name VARCHAR(120) NOT NULL DEFAULT '',
            query_text TEXT NOT NULL DEFAULT '',
            criteria JSONB NOT NULL DEFAULT '{}'::jsonb,
            intent_kind VARCHAR(24) NOT NULL DEFAULT 'peer',
            last_result_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
            last_run_at TIMESTAMPTZ
        )
        """
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_saved_searches_user_id ON public.saved_searches (user_id)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS public.saved_searches")
