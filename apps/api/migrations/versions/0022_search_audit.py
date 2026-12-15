"""Search audit tables (P0.3): search_events + profile_impressions, deny-by-default RLS.

Revision ID: 0022_search_audit
Revises: 0021_remove_auto_send_outreach
Create Date: 2026-12-16
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision: str = "0022_search_audit"
down_revision: Union[str, None] = "0021_remove_auto_send_outreach"
branch_labels: Union[str, None] = None
depends_on: Union[str, None] = None


def upgrade() -> None:
    # Idempotent DDL (IF NOT EXISTS): prod tables were pre-created via the Supabase
    # mirror before deploy, and the entrypoint migrates on boot — a plain
    # create_table would collide ('relation already exists') and fail the deploy.
    # One statement per execute: the asyncpg driver rejects multi-command strings.
    for stmt in (
        """CREATE TABLE IF NOT EXISTS public.search_events (
            id UUID PRIMARY KEY,
            user_id UUID NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
            intent_kind VARCHAR(24) NOT NULL DEFAULT 'peer',
            hiring_direction VARCHAR(24) NOT NULL DEFAULT '',
            query_hash VARCHAR(64) NOT NULL,
            result_count INTEGER NOT NULL DEFAULT 0,
            result_user_ids JSONB NOT NULL DEFAULT '[]',
            latency_ms INTEGER NOT NULL DEFAULT 0,
            llm_calls INTEGER NOT NULL DEFAULT 0,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )""",
        "CREATE INDEX IF NOT EXISTS ix_search_events_user_created ON public.search_events (user_id, created_at DESC)",
        "CREATE INDEX IF NOT EXISTS ix_search_events_user_id ON public.search_events (user_id)",
        "CREATE INDEX IF NOT EXISTS ix_search_events_created_at ON public.search_events (created_at)",
        """CREATE TABLE IF NOT EXISTS public.profile_impressions (
            id UUID PRIMARY KEY,
            viewer_id UUID NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
            profile_user_id UUID NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
            search_event_id UUID REFERENCES public.search_events(id) ON DELETE SET NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )""",
        "CREATE INDEX IF NOT EXISTS ix_impressions_profile_created ON public.profile_impressions (profile_user_id, created_at DESC)",
        "CREATE INDEX IF NOT EXISTS ix_profile_impressions_viewer_id ON public.profile_impressions (viewer_id)",
        "CREATE INDEX IF NOT EXISTS ix_profile_impressions_profile_user_id ON public.profile_impressions (profile_user_id)",
        "CREATE INDEX IF NOT EXISTS ix_profile_impressions_search_event_id ON public.profile_impressions (search_event_id)",
        "CREATE INDEX IF NOT EXISTS ix_profile_impressions_created_at ON public.profile_impressions (created_at)",
    ):
        op.execute(stmt)

    # Deny-by-default for PostgREST/anon (same pattern as 0017); API uses DB owner.
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_namespace WHERE nspname = 'auth') THEN
                ALTER TABLE public.search_events ENABLE ROW LEVEL SECURITY;
                ALTER TABLE public.profile_impressions ENABLE ROW LEVEL SECURITY;
            END IF;
        END
        $$
        """
    )


def downgrade() -> None:
    op.drop_table("profile_impressions")
    op.drop_table("search_events")
