"""Billing columns (users.plan + Paddle ids/status).

Revision ID: 0025_billing_plan
Revises: 0024_onboarding_goals
Create Date: 2026-12-16
"""
from typing import Sequence, Union

from alembic import op


revision: str = "0025_billing_plan"
down_revision: Union[str, None] = "0024_onboarding_goals"
branch_labels: Union[str, None] = None
depends_on: Union[str, None] = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE public.users ADD COLUMN IF NOT EXISTS plan VARCHAR(16) NOT NULL DEFAULT 'free'"
    )
    op.execute(
        "ALTER TABLE public.users ADD COLUMN IF NOT EXISTS paddle_customer_id VARCHAR(64)"
    )
    op.execute(
        "ALTER TABLE public.users ADD COLUMN IF NOT EXISTS paddle_subscription_id VARCHAR(64)"
    )
    op.execute(
        "ALTER TABLE public.users ADD COLUMN IF NOT EXISTS subscription_status VARCHAR(24)"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE public.users DROP COLUMN IF EXISTS subscription_status")
    op.execute("ALTER TABLE public.users DROP COLUMN IF EXISTS paddle_subscription_id")
    op.execute("ALTER TABLE public.users DROP COLUMN IF EXISTS paddle_customer_id")
    op.execute("ALTER TABLE public.users DROP COLUMN IF EXISTS plan")
