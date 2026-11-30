"""Blocks, reports, contact handoff and per-section profile redaction.

Revision ID: 0002_safety_and_handoff
Revises: 0001_initial
Create Date: 2026-11-30
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0002_safety_and_handoff"
down_revision: Union[str, None] = "0001_initial"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


DDL = [
    """ALTER TABLE public.users ADD COLUMN IF NOT EXISTS contact_note VARCHAR(240)""",
    """ALTER TABLE public.profiles ADD COLUMN IF NOT EXISTS hidden_sections JSONB NOT NULL DEFAULT '[]'::jsonb""",
    """CREATE TABLE IF NOT EXISTS public.blocks (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        blocker_id UUID NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
        blocked_id UUID NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        CONSTRAINT uq_blocks_pair UNIQUE (blocker_id, blocked_id)
    )""",
    """CREATE TABLE IF NOT EXISTS public.reports (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        reporter_id UUID NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
        subject_user_id UUID NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
        reason VARCHAR(80) NOT NULL,
        details TEXT NOT NULL DEFAULT '',
        status VARCHAR(30) NOT NULL DEFAULT 'open',
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )""",
    "CREATE INDEX IF NOT EXISTS ix_blocks_blocker ON public.blocks(blocker_id)",
    "CREATE INDEX IF NOT EXISTS ix_blocks_blocked ON public.blocks(blocked_id)",
    "CREATE INDEX IF NOT EXISTS ix_reports_status ON public.reports(status, created_at DESC)",
]

DOWNGRADE = [
    "DROP TABLE IF EXISTS public.reports",
    "DROP TABLE IF EXISTS public.blocks",
    "ALTER TABLE public.profiles DROP COLUMN IF EXISTS hidden_sections",
    "ALTER TABLE public.users DROP COLUMN IF EXISTS contact_note",
]


def upgrade() -> None:
    for statement in DDL:
        op.execute(statement)
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_namespace WHERE nspname = 'auth') THEN
                ALTER TABLE public.blocks ENABLE ROW LEVEL SECURITY;
                ALTER TABLE public.reports ENABLE ROW LEVEL SECURITY;
                DROP POLICY IF EXISTS blocks_owner_policy ON public.blocks;
                CREATE POLICY blocks_owner_policy ON public.blocks FOR ALL USING (auth.uid() = blocker_id);
                DROP POLICY IF EXISTS reports_reporter_policy ON public.reports;
                CREATE POLICY reports_reporter_policy ON public.reports FOR ALL USING (auth.uid() = reporter_id);
            END IF;
        END
        $$;
        """
    )


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
