"""Saved-search alert state.

Revision ID: 0031_saved_search_alerts
Revises: 0030_usage_counters
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0031_saved_search_alerts"
down_revision: Union[str, None] = "0030_usage_counters"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE public.saved_searches "
        "ADD COLUMN IF NOT EXISTS alerts_enabled BOOLEAN NOT NULL DEFAULT true"
    )
    op.execute(
        "ALTER TABLE public.saved_searches "
        "ADD COLUMN IF NOT EXISTS last_alerted_at TIMESTAMPTZ"
    )


def downgrade() -> None:
    op.execute(
        "ALTER TABLE public.saved_searches DROP COLUMN IF EXISTS last_alerted_at"
    )
    op.execute(
        "ALTER TABLE public.saved_searches DROP COLUMN IF EXISTS alerts_enabled"
    )
