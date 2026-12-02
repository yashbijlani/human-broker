"""Supabase identity keying, deletion tombstones, and RLS parity.

Two problems this revision closes:

1. Supabase identities were resolved by matching the token's email to a local account, so a
   second identity for the same address inherited that account. Identities are now keyed on
   the Supabase `sub` (`users.auth_subject`), and email-linking is a one-time upgrade that
   requires a confirmed mailbox and a local account with no password.
2. The original schema applied its RLS policies in `supabase/migrations` only, so a database
   built purely with Alembic (or `create_all`) had RLS enabled on `ai_invocations` and nothing
   else. The full policy set, including `profile_embeddings`, is created here idempotently.

Revision ID: 0008_security_hardening
Revises: 0007_profile_search_vector
Create Date: 2026-12-02
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0008_security_hardening"
down_revision: Union[str, None] = "0007_profile_search_vector"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# (table, policy name, predicate, command) — every predicate is "rows this user owns".
POLICIES = [
    ("users", "users_self_policy", "auth.uid() = id", "ALL"),
    ("profiles", "profiles_owner_policy", "auth.uid() = user_id", "ALL"),
    ("agent_messages", "messages_owner_policy", "auth.uid() = user_id", "ALL"),
    ("pending_outreaches", "pending_outreaches_owner_policy", "auth.uid() = user_id", "ALL"),
    (
        "introduction_requests",
        "intro_requests_participant_policy",
        "auth.uid() = sender_id OR auth.uid() = recipient_id",
        "SELECT",
    ),
    ("idempotency_keys", "idempotency_owner_policy", "auth.uid() = user_id", "ALL"),
    ("blocks", "blocks_owner_policy", "auth.uid() = blocker_id", "ALL"),
    ("reports", "reports_reporter_policy", "auth.uid() = reporter_id", "ALL"),
    ("ai_invocations", "ai_invocations_owner_policy", "auth.uid() = user_id", "SELECT"),
    (
        "profile_embeddings",
        "profile_embeddings_owner_policy",
        "auth.uid() = user_id",
        "SELECT",
    ),
]


def upgrade() -> None:
    op.execute(
        "ALTER TABLE public.users ADD COLUMN IF NOT EXISTS auth_subject VARCHAR(128)"
    )
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS ix_users_auth_subject "
        "ON public.users (auth_subject)"
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS public.deleted_identities (
            subject VARCHAR(128) PRIMARY KEY,
            email_hash VARCHAR(64) NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_deleted_identities_email_hash "
        "ON public.deleted_identities (email_hash)"
    )

    # `create_all` never got these either, so a database created from the ORM accepted
    # arbitrary role/status strings. NOT VALID keeps the deploy safe on legacy rows while
    # still enforcing the domain for every new write.
    op.execute(
        """
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM pg_constraint WHERE conname = 'ck_agent_messages_role'
            ) THEN
                ALTER TABLE public.agent_messages
                    ADD CONSTRAINT ck_agent_messages_role
                    CHECK (role IN ('user', 'assistant', 'system')) NOT VALID;
            END IF;
            IF NOT EXISTS (
                SELECT 1 FROM pg_constraint
                WHERE conname = 'ck_introduction_requests_status'
            ) THEN
                ALTER TABLE public.introduction_requests
                    ADD CONSTRAINT ck_introduction_requests_status
                    CHECK (status IN ('pending', 'accepted', 'declined')) NOT VALID;
            END IF;
        END
        $$;
        """
    )

    policies = "".join(
        f"""
                ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY;
                DROP POLICY IF EXISTS {name} ON public.{table};
                CREATE POLICY {name} ON public.{table}
                    FOR {command} USING ({predicate});"""
        for table, name, predicate, command in POLICIES
    )
    op.execute(
        f"""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_namespace WHERE nspname = 'auth') THEN
                {policies}
                -- Tombstones are server-side bookkeeping: enabled, deliberately policy-less.
                ALTER TABLE public.deleted_identities ENABLE ROW LEVEL SECURITY;
            END IF;
        END
        $$;
        """
    )


def downgrade() -> None:
    policies = "".join(
        f"DROP POLICY IF EXISTS {name} ON public.{table};"
        for table, name, _, _ in reversed(POLICIES)
    )
    op.execute(
        f"""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_namespace WHERE nspname = 'auth') THEN
                {policies}
                IF to_regclass('public.deleted_identities') IS NOT NULL THEN
                    ALTER TABLE public.deleted_identities DISABLE ROW LEVEL SECURITY;
                END IF;
                IF to_regclass('public.profile_embeddings') IS NOT NULL THEN
                    ALTER TABLE public.profile_embeddings DISABLE ROW LEVEL SECURITY;
                END IF;
            END IF;
        END
        $$;
        """
    )
    op.execute("ALTER TABLE public.introduction_requests DROP CONSTRAINT IF EXISTS ck_introduction_requests_status")
    op.execute("ALTER TABLE public.agent_messages DROP CONSTRAINT IF EXISTS ck_agent_messages_role")
    op.execute("DROP TABLE IF EXISTS public.deleted_identities")
    op.execute("DROP INDEX IF EXISTS public.ix_users_auth_subject")
    op.execute("ALTER TABLE public.users DROP COLUMN IF EXISTS auth_subject")
