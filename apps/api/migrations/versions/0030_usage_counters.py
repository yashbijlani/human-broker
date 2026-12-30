"""Atomic per-user usage counters for quota enforcement.

Revision ID: 0030_usage_counters
Revises: 0029_saved_searches_rls
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0030_usage_counters"
down_revision: Union[str, None] = "0029_saved_searches_rls"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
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
        )
        """
    )
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_namespace WHERE nspname = 'auth') THEN
                ALTER TABLE public.usage_counters ENABLE ROW LEVEL SECURITY;
            END IF;
        END
        $$;
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS public.usage_counters")
