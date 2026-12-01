"""Provisional compatibility for asynchronous dispatch evaluation.

Revision ID: 0006_compat_status
Revises: 8cfe5b5eba77
Create Date: 2026-12-01
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0006_compat_status"
down_revision: Union[str, None] = "8cfe5b5eba77"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE public.introduction_requests
        ADD COLUMN IF NOT EXISTS compatibility_status VARCHAR(20) NOT NULL DEFAULT 'evaluated'
        """
    )


def downgrade() -> None:
    op.execute(
        "ALTER TABLE public.introduction_requests DROP COLUMN IF EXISTS compatibility_status"
    )
