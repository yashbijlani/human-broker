"""Search audit tables (P0.3): search_events + profile_impressions, deny-by-default RLS.

Revision ID: 0022_search_audit
Revises: 0021_remove_auto_send_outreach
Create Date: 2026-12-16
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision: str = "0022_search_audit"
down_revision: Union[str, None] = "0021_remove_auto_send_outreach"
branch_labels: Union[str, None] = None
depends_on: Union[str, None] = None


def upgrade() -> None:
    op.create_table(
        "search_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("intent_kind", sa.String(24), nullable=False, server_default="peer"),
        sa.Column("hiring_direction", sa.String(24), nullable=False, server_default=""),
        sa.Column("query_hash", sa.String(64), nullable=False),
        sa.Column("result_count", sa.Integer, nullable=False, server_default="0"),
        sa.Column(
            "result_user_ids", postgresql.JSONB, nullable=False, server_default="[]"
        ),
        sa.Column("latency_ms", sa.Integer, nullable=False, server_default="0"),
        sa.Column("llm_calls", sa.Integer, nullable=False, server_default="0"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index(
        "ix_search_events_user_created",
        "search_events",
        ["user_id", sa.text("created_at DESC")],
    )
    op.create_index("ix_search_events_user_id", "search_events", ["user_id"])
    op.create_index("ix_search_events_created_at", "search_events", ["created_at"])

    op.create_table(
        "profile_impressions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "viewer_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "profile_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "search_event_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("search_events.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index(
        "ix_impressions_profile_created",
        "profile_impressions",
        ["profile_user_id", sa.text("created_at DESC")],
    )
    op.create_index("ix_profile_impressions_viewer_id", "profile_impressions", ["viewer_id"])
    op.create_index(
        "ix_profile_impressions_profile_user_id", "profile_impressions", ["profile_user_id"]
    )
    op.create_index(
        "ix_profile_impressions_search_event_id", "profile_impressions", ["search_event_id"]
    )
    op.create_index("ix_profile_impressions_created_at", "profile_impressions", ["created_at"])

    # Deny-by-default for PostgREST/anon (same pattern as 0017); API uses DB owner.
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_namespace WHERE nspname = 'auth') THEN
                ALTER TABLE public.search_events ENABLE ROW LEVEL SECURITY;
                ALTER TABLE public.profile_impressions ENABLE ROW LEVEL SECURITY;
            END IF;
        END
        $$
        """
    )


def downgrade() -> None:
    op.drop_table("profile_impressions")
    op.drop_table("search_events")
