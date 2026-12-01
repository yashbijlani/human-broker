"""Snapshot the client-safe profile summary onto outgoing requests.

Revision ID: 0005_profile_summary
Revises: 0004_read_state_and_constraints
Create Date: 2026-12-01
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0005_profile_summary"
down_revision: Union[str, None] = "0004_read_state_and_constraints"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE public.introduction_requests
        ADD COLUMN IF NOT EXISTS sender_profile_summary JSONB NOT NULL DEFAULT '{}'::jsonb
        """
    )


def downgrade() -> None:
    op.execute(
        "ALTER TABLE public.introduction_requests DROP COLUMN IF EXISTS sender_profile_summary"
    )
