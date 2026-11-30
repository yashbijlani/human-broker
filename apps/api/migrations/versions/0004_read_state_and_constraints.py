"""Read-state columns, pending-pair uniqueness, and full-text prefilter index.

Revision ID: 0004_read_state_and_constraints
Revises: 0003_telemetry_rls
Create Date: 2026-11-30
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0004_read_state_and_constraints"
down_revision: Union[str, None] = "0003_telemetry_rls"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


DDL = [
    "ALTER TABLE public.users ADD COLUMN IF NOT EXISTS incoming_seen_at TIMESTAMPTZ",
    "ALTER TABLE public.users ADD COLUMN IF NOT EXISTS outgoing_seen_at TIMESTAMPTZ",
    # Collapse any historical duplicate pending pairs before enforcing uniqueness.
    """
    UPDATE public.introduction_requests r
    SET status = 'declined'
    WHERE r.status = 'pending'
      AND r.id NOT IN (
          SELECT DISTINCT ON (sender_id, recipient_id) id
          FROM public.introduction_requests
          WHERE status = 'pending'
          ORDER BY sender_id, recipient_id, created_at ASC
      )
    """,
    """
    CREATE UNIQUE INDEX IF NOT EXISTS uq_pending_intro_pair
    ON public.introduction_requests (sender_id, recipient_id)
    WHERE status = 'pending'
    """,
    """
    CREATE INDEX IF NOT EXISTS ix_profiles_fts
    ON public.profiles
    USING gin (to_tsvector('simple', headline || ' ' || profile_markdown))
    """,
]

DOWNGRADE = [
    "DROP INDEX IF EXISTS public.ix_profiles_fts",
    "DROP INDEX IF EXISTS public.uq_pending_intro_pair",
    "ALTER TABLE public.users DROP COLUMN IF EXISTS outgoing_seen_at",
    "ALTER TABLE public.users DROP COLUMN IF EXISTS incoming_seen_at",
]


def upgrade() -> None:
    for statement in DDL:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
