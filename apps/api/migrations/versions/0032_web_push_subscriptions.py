"""Web Push subscriptions."""

from alembic import op

revision = "0032_web_push_subscriptions"
down_revision = "0031_saved_search_alerts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""CREATE TABLE IF NOT EXISTS public.push_subscriptions (
    id UUID PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
    endpoint TEXT NOT NULL UNIQUE,
    p256dh TEXT NOT NULL,
    auth TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
""")
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_push_subscriptions_user_id "
        "ON public.push_subscriptions (user_id)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS public.push_subscriptions")
