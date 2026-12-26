"""Search funnel counts on search_events.

Revision ID: 0028_search_funnel
Revises: 0027_saved_searches
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0028_search_funnel"
down_revision: Union[str, None] = "0027_saved_searches"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE public.search_events ADD COLUMN IF NOT EXISTS funnel JSONB NOT NULL DEFAULT '{}'::jsonb"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE public.search_events DROP COLUMN IF EXISTS funnel")
