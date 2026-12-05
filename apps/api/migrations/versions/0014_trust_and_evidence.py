"""Email verification, age attestation, and message evidence on reports.

Revision ID: 0014_trust_and_evidence
Revises: 0013_conversations
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0014_trust_and_evidence"
down_revision = "0013_conversations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("date_of_birth", sa.Date(), nullable=True))
    op.add_column(
        "users", sa.Column("adult_attested_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "users", sa.Column("email_verified_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column("reports", sa.Column("message_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.add_column(
        "reports",
        sa.Column("body_snapshot", sa.Text(), nullable=False, server_default=""),
    )
    op.create_foreign_key(
        "fk_reports_message_id_conversation_messages",
        "reports",
        "conversation_messages",
        ["message_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_table(
        "email_tokens",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("purpose", sa.String(20), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index("ix_email_tokens_user_id", "email_tokens", ["user_id"])
    op.create_index("ix_email_tokens_purpose", "email_tokens", ["purpose"])
    op.create_index("ix_email_tokens_token_hash", "email_tokens", ["token_hash"], unique=True)


def downgrade() -> None:
    op.drop_table("email_tokens")
    op.drop_constraint(
        "fk_reports_message_id_conversation_messages", "reports", type_="foreignkey"
    )
    op.drop_column("reports", "body_snapshot")
    op.drop_column("reports", "message_id")
    op.drop_column("users", "email_verified_at")
    op.drop_column("users", "adult_attested_at")
    op.drop_column("users", "date_of_birth")
