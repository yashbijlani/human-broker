"""Remove users.auto_send_outreach (audit P0.4: drafts are always human-approved).

Revision ID: 0021_remove_auto_send_outreach
Revises: 0020_intent_consent_flags
Create Date: 2026-12-16
"""
from typing import Sequence, Union

from alembic import op


revision: str = "0021_remove_auto_send_outreach"
down_revision: Union[str, None] = "0020_intent_consent_flags"
branch_labels: Union[str, None] = None
depends_on: Union[str, None] = None


def upgrade() -> None:
    op.execute("ALTER TABLE public.users DROP COLUMN IF EXISTS auto_send_outreach")


def downgrade() -> None:
    op.execute(
        "ALTER TABLE public.users ADD COLUMN IF NOT EXISTS auto_send_outreach BOOLEAN NOT NULL DEFAULT false"
    )
