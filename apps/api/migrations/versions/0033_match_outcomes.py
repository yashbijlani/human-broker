"""Matching outcome feedback columns."""

from alembic import op

revision = "0033_match_outcomes"
down_revision = "0032_web_push_subscriptions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE public.introduction_requests ADD COLUMN IF NOT EXISTS decline_reason VARCHAR(40)")
    op.execute("ALTER TABLE public.introduction_requests ADD COLUMN IF NOT EXISTS outcome_feedback VARCHAR(24)")
    op.execute("ALTER TABLE public.introduction_requests ADD COLUMN IF NOT EXISTS outcome_feedback_at TIMESTAMPTZ")


def downgrade() -> None:
    op.execute("ALTER TABLE public.introduction_requests DROP COLUMN IF EXISTS outcome_feedback_at")
    op.execute("ALTER TABLE public.introduction_requests DROP COLUMN IF EXISTS outcome_feedback")
    op.execute("ALTER TABLE public.introduction_requests DROP COLUMN IF EXISTS decline_reason")
