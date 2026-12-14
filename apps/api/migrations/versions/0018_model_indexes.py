"""Declare on the database the indexes the models have long assumed.

`alembic check` drift fix: `index=True` on IdempotencyKey.user_id/created_at and
Report.reporter_id/subject_user_id only ever existed on create_all databases — migrated
databases never got them. Create them for real.

Revision ID: 0018_model_indexes
Revises: 0017_audit_hardening
Create Date: 2026-12-14
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0018_model_indexes"
down_revision: Union[str, None] = "0017_audit_hardening"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

INDEXES = [
    "CREATE INDEX IF NOT EXISTS ix_idempotency_keys_user_id ON public.idempotency_keys(user_id)",
    "CREATE INDEX IF NOT EXISTS ix_idempotency_keys_created_at ON public.idempotency_keys(created_at)",
    "CREATE INDEX IF NOT EXISTS ix_reports_reporter_id ON public.reports(reporter_id)",
    "CREATE INDEX IF NOT EXISTS ix_reports_subject_user_id ON public.reports(subject_user_id)",
]


def upgrade() -> None:
    for stmt in INDEXES:
        op.execute(stmt)
    # Redundant with the uq_email_tokens_token_hash constraint every migrated DB has.
    op.execute("DROP INDEX IF EXISTS public.ix_email_tokens_token_hash")


def downgrade() -> None:
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS ix_email_tokens_token_hash "
        "ON public.email_tokens(token_hash)"
    )
    op.execute("DROP INDEX IF EXISTS public.ix_reports_subject_user_id")
    op.execute("DROP INDEX IF EXISTS public.ix_reports_reporter_id")
    op.execute("DROP INDEX IF EXISTS public.ix_idempotency_keys_created_at")
    op.execute("DROP INDEX IF EXISTS public.ix_idempotency_keys_user_id")
