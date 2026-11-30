"""Initial Human Broker schema.

Revision ID: 0001_initial
Revises:
Create Date: 2026-11-30

Idempotent by design: this baseline runs safely against both a fresh database and the
original prototype database, so existing local installations adopt Alembic without a
manual wipe. Later revisions are generated normally with `alembic revision --autogenerate`.
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0001_initial"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


DDL = [
    """CREATE TABLE IF NOT EXISTS public.users (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        email VARCHAR(320) UNIQUE NOT NULL,
        password_hash VARCHAR(255) NOT NULL DEFAULT '',
        display_name VARCHAR(120) NOT NULL,
        agent_name VARCHAR(120) NOT NULL,
        agent_handle VARCHAR(120) UNIQUE NOT NULL,
        is_demo BOOLEAN NOT NULL DEFAULT FALSE,
        incoming_filter_instruction TEXT,
        notifications_enabled BOOLEAN NOT NULL DEFAULT TRUE,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )""",
    """ALTER TABLE public.users ADD COLUMN IF NOT EXISTS notifications_enabled BOOLEAN NOT NULL DEFAULT TRUE""",
    """CREATE TABLE IF NOT EXISTS public.profiles (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        user_id UUID UNIQUE NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
        display_name VARCHAR(120) NOT NULL,
        headline VARCHAR(240) NOT NULL DEFAULT '',
        profile_markdown TEXT NOT NULL DEFAULT '',
        wiki_log TEXT NOT NULL DEFAULT '',
        structured_data JSONB NOT NULL DEFAULT '{}'::jsonb,
        profile_approved BOOLEAN NOT NULL DEFAULT FALSE,
        profile_approved_at TIMESTAMPTZ,
        version INTEGER NOT NULL DEFAULT 1,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )""",
    """CREATE TABLE IF NOT EXISTS public.agent_messages (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        user_id UUID NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
        role VARCHAR(20) NOT NULL,
        content TEXT NOT NULL,
        metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )""",
    """CREATE TABLE IF NOT EXISTS public.pending_outreaches (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        user_id UUID NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
        search_intent TEXT NOT NULL,
        search_criteria JSONB NOT NULL DEFAULT '{}'::jsonb,
        selected_candidates JSONB NOT NULL DEFAULT '[]'::jsonb,
        status VARCHAR(40) NOT NULL DEFAULT 'awaiting_profile_approval',
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )""",
    """CREATE TABLE IF NOT EXISTS public.introduction_requests (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        sender_id UUID NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
        recipient_id UUID NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
        sender_name VARCHAR(120) NOT NULL,
        sender_agent_handle VARCHAR(120) NOT NULL,
        recipient_name VARCHAR(120) NOT NULL,
        recipient_agent_handle VARCHAR(120) NOT NULL,
        search_intent TEXT NOT NULL,
        search_criteria JSONB NOT NULL DEFAULT '{}'::jsonb,
        sender_profile_md TEXT NOT NULL,
        sender_reason TEXT NOT NULL,
        sender_match_score INTEGER NOT NULL DEFAULT 80,
        compatibility_score INTEGER NOT NULL DEFAULT 80,
        compatibility_explanation TEXT NOT NULL,
        compatibility_breakdown JSONB NOT NULL DEFAULT '{}'::jsonb,
        agent_rank INTEGER NOT NULL DEFAULT 1,
        agent_custom_note TEXT,
        matches_active_filter BOOLEAN NOT NULL DEFAULT TRUE,
        status VARCHAR(20) NOT NULL DEFAULT 'pending',
        responded_at TIMESTAMPTZ,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )""",
    """CREATE TABLE IF NOT EXISTS public.idempotency_keys (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        user_id UUID NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
        endpoint VARCHAR(120) NOT NULL,
        key VARCHAR(200) NOT NULL,
        status_code INTEGER NOT NULL DEFAULT 200,
        response JSONB NOT NULL DEFAULT '{}'::jsonb,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        CONSTRAINT uq_idempotency_user_endpoint_key UNIQUE (user_id, endpoint, key)
    )""",
    """CREATE TABLE IF NOT EXISTS public.ai_invocations (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        user_id UUID REFERENCES public.users(id) ON DELETE SET NULL,
        request_id VARCHAR(80),
        provider VARCHAR(60) NOT NULL,
        model VARCHAR(120) NOT NULL,
        operation VARCHAR(80) NOT NULL,
        latency_ms INTEGER NOT NULL,
        input_tokens INTEGER,
        output_tokens INTEGER,
        success BOOLEAN NOT NULL,
        error_code VARCHAR(80),
        metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )""",
    "CREATE INDEX IF NOT EXISTS ix_profiles_user_id ON public.profiles(user_id)",
    "CREATE INDEX IF NOT EXISTS ix_agent_messages_user_created ON public.agent_messages(user_id, created_at)",
    "CREATE INDEX IF NOT EXISTS ix_pending_outreaches_user_id ON public.pending_outreaches(user_id)",
    "CREATE INDEX IF NOT EXISTS ix_intro_sender ON public.introduction_requests(sender_id, created_at DESC)",
    "CREATE INDEX IF NOT EXISTS ix_intro_recipient ON public.introduction_requests(recipient_id, agent_rank, compatibility_score DESC)",
    "CREATE INDEX IF NOT EXISTS ix_idempotency_lookup ON public.idempotency_keys(user_id, endpoint, key)",
    "CREATE INDEX IF NOT EXISTS ix_ai_invocations_user_created ON public.ai_invocations(user_id, created_at)",
]

DOWNGRADE = [
    "DROP TABLE IF EXISTS public.idempotency_keys",
    "DROP TABLE IF EXISTS public.ai_invocations",
    "DROP TABLE IF EXISTS public.introduction_requests",
    "DROP TABLE IF EXISTS public.pending_outreaches",
    "DROP TABLE IF EXISTS public.agent_messages",
    "DROP TABLE IF EXISTS public.profiles",
    "DROP TABLE IF EXISTS public.users",
]


def upgrade() -> None:
    op.execute('CREATE EXTENSION IF NOT EXISTS "pgcrypto"')
    for statement in DDL:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
