"""Grant first-party accounts an unlimited outreach ceiling.

Revision ID: 0011_unlimited_outreach
Revises: 0010_outreach_approval
"""

import sqlalchemy as sa
from alembic import op

revision = "0011_unlimited_outreach"
down_revision = "0010_outreach_approval"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "unlimited_outreach", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
    )


def downgrade() -> None:
    op.drop_column("users", "unlimited_outreach")
