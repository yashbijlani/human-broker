"""Indexes the models declare but migrated databases never got; drop redundant unique indexes.

Found by `alembic check` against a fresh database (CI): the single-column `index=True`
indexes on agent_messages/ai_invocations/introduction_requests/pending_outreaches only ever
existed on create_all databases. Conversely create_all databases carry unique *indexes*
named ix_users_email/ix_users_agent_handle/ix_profiles_user_id duplicating the unique
constraints migration 0001 created — drop those for one canonical shape.

Revision ID: 0019_fresh_db_indexes
Revises: 0018_model_indexes
Create Date: 2026-12-14
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0019_fresh_db_indexes"
down_revision: Union[str, None] = "0018_model_indexes"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

CREATE_INDEXES = [
    "CREATE INDEX IF NOT EXISTS ix_agent_messages_created_at ON public.agent_messages(created_at)",
    "CREATE INDEX IF NOT EXISTS ix_agent_messages_user_id ON public.agent_messages(user_id)",
    "CREATE INDEX IF NOT EXISTS ix_ai_invocations_created_at ON public.ai_invocations(created_at)",
    "CREATE INDEX IF NOT EXISTS ix_ai_invocations_operation ON public.ai_invocations(operation)",
    "CREATE INDEX IF NOT EXISTS ix_ai_invocations_request_id ON public.ai_invocations(request_id)",
    "CREATE INDEX IF NOT EXISTS ix_ai_invocations_user_id ON public.ai_invocations(user_id)",
    "CREATE INDEX IF NOT EXISTS ix_introduction_requests_agent_rank ON public.introduction_requests(agent_rank)",
    "CREATE INDEX IF NOT EXISTS ix_introduction_requests_compatibility_score ON public.introduction_requests(compatibility_score)",
    "CREATE INDEX IF NOT EXISTS ix_introduction_requests_recipient_id ON public.introduction_requests(recipient_id)",
    "CREATE INDEX IF NOT EXISTS ix_introduction_requests_sender_id ON public.introduction_requests(sender_id)",
    "CREATE INDEX IF NOT EXISTS ix_introduction_requests_status ON public.introduction_requests(status)",
    "CREATE INDEX IF NOT EXISTS ix_pending_outreaches_status ON public.pending_outreaches(status)",
]

DROP_INDEXES = [
    "DROP INDEX IF EXISTS public.ix_users_email",
    "DROP INDEX IF EXISTS public.ix_users_agent_handle",
    "DROP INDEX IF EXISTS public.ix_profiles_user_id",
]


def upgrade() -> None:
    for stmt in DROP_INDEXES + CREATE_INDEXES:
        op.execute(stmt)


def downgrade() -> None:
    for stmt in reversed(CREATE_INDEXES):
        name = stmt.split("EXISTS ")[1].split(" ON")[0]
        op.execute(f"DROP INDEX IF EXISTS public.{name}")
    op.execute("CREATE UNIQUE INDEX IF NOT EXISTS ix_users_email ON public.users(email)")
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS ix_users_agent_handle ON public.users(agent_handle)"
    )
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS ix_profiles_user_id ON public.profiles(user_id)"
    )
