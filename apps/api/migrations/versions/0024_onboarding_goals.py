"""Onboarding goals checklist columns (P1): users.onboarding_goals + _completed_at.

Revision ID: 0024_onboarding_goals
Revises: 0023_conversation_pair_unique
Create Date: 2026-12-16
"""
from typing import Sequence, Union

from alembic import op


revision: str = "0024_onboarding_goals"
down_revision: Union[str, None] = "0023_conversation_pair_unique"
branch_labels: Union[str, None] = None
depends_on: Union[str, None] = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE public.users ADD COLUMN IF NOT EXISTS onboarding_goals JSONB NOT NULL DEFAULT '[]'"
    )
    op.execute(
        "ALTER TABLE public.users ADD COLUMN IF NOT EXISTS onboarding_completed_at TIMESTAMPTZ"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE public.users DROP COLUMN IF EXISTS onboarding_completed_at")
    op.execute("ALTER TABLE public.users DROP COLUMN IF EXISTS onboarding_goals")
