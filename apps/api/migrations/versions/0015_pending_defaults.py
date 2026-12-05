"""Align defaults with the values the code writes.

Revision ID: 0015_pending_defaults
Revises: 0014_trust_and_evidence
"""

from alembic import op

revision = "0015_pending_defaults"
down_revision = "0014_trust_and_evidence"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE pending_outreaches ALTER COLUMN status SET DEFAULT 'awaiting_approval'"
    )
    # Older databases bootstrapped with create_all may lack the partial index.
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_pending_intro_pair "
        "ON introduction_requests (sender_id, recipient_id) WHERE status = 'pending'"
    )


def downgrade() -> None:
    op.execute(
        "ALTER TABLE pending_outreaches ALTER COLUMN status SET DEFAULT 'awaiting_profile_approval'"
    )
