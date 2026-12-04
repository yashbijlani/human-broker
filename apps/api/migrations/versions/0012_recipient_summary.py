"""Store the recipient's client-safe summary on an introduction request.

Revision ID: 0012_recipient_summary
Revises: 0011_unlimited_outreach
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0012_recipient_summary"
down_revision = "0011_unlimited_outreach"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "introduction_requests",
        sa.Column(
            "recipient_profile_summary",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
    )


def downgrade() -> None:
    op.drop_column("introduction_requests", "recipient_profile_summary")
