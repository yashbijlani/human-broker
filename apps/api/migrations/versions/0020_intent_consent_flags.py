"""Intent consent flags on users: recruiter opt-in and dating opt-in.

Revision ID: 0020_intent_consent_flags
Revises: 0019_fresh_db_indexes
Create Date: 2026-12-15
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0020_intent_consent_flags"
down_revision: Union[str, None] = "0019_fresh_db_indexes"
branch_labels: Union[str, None] = None
depends_on: Union[str, None] = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "open_to_recruiter_contact",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )
    op.add_column(
        "users",
        sa.Column(
            "dating_open",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )


def downgrade() -> None:
    op.drop_column("users", "dating_open")
    op.drop_column("users", "open_to_recruiter_contact")
