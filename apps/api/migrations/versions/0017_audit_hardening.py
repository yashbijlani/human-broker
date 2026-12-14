"""Audit hardening: token revocation version, SELECT-only RLS, deny-by-default tables.

1. `users.token_version` — password reset bumps it; local JWTs carry it and stale versions
   are rejected, so a reset revokes prior sessions.
2. Owner RLS policies created FOR ALL in 0008 let any authenticated user PATCH privileged
   columns (`profile_approved`, `auth_subject`, `email_verified_at`) straight through
   PostgREST. Writes belong to the API (service role bypasses RLS); policies become SELECT.
3. Tables added after 0008 (`conversations`, `conversation_messages`, `email_tokens`,
   `user_avatars`) get RLS enabled with no policies: deny-by-default for anon/authenticated.

Revision ID: 0017_audit_hardening
Revises: 0016_avatars_and_handles
Create Date: 2026-12-14
"""
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "0017_audit_hardening"
down_revision: Union[str, None] = "0016_avatars_and_handles"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# (table, policy, predicate) — recreated as SELECT-only; API writes use the service role.
SELECT_POLICIES = [
    ("users", "users_self_policy", "auth.uid() = id"),
    ("profiles", "profiles_owner_policy", "auth.uid() = user_id"),
    ("agent_messages", "messages_owner_policy", "auth.uid() = user_id"),
    ("pending_outreaches", "pending_outreaches_owner_policy", "auth.uid() = user_id"),
    ("idempotency_keys", "idempotency_owner_policy", "auth.uid() = user_id"),
    ("blocks", "blocks_owner_policy", "auth.uid() = blocker_id"),
    ("reports", "reports_reporter_policy", "auth.uid() = reporter_id"),
]
ALL_TABLES = {("users", "users_self_policy"), ("profiles", "profiles_owner_policy"),
              ("agent_messages", "messages_owner_policy"),
              ("pending_outreaches", "pending_outreaches_owner_policy"),
              ("idempotency_keys", "idempotency_owner_policy"),
              ("blocks", "blocks_owner_policy"), ("reports", "reports_reporter_policy")}
DENY_TABLES = ["conversations", "conversation_messages", "email_tokens", "user_avatars"]


def upgrade() -> None:
    # IF NOT EXISTS: the Supabase SQL mirror may have applied this first on prod.
    op.execute(
        "ALTER TABLE public.users ADD COLUMN IF NOT EXISTS token_version "
        "INTEGER NOT NULL DEFAULT 0"
    )
    policies = "".join(
        f"""
                DROP POLICY IF EXISTS {name} ON public.{table};
                CREATE POLICY {name} ON public.{table}
                    FOR SELECT USING ({predicate});"""
        for table, name, predicate in SELECT_POLICIES
    )
    deny = "".join(
        f"""
                IF to_regclass('public.{table}') IS NOT NULL THEN
                    ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY;
                END IF;"""
        for table in DENY_TABLES
    )
    op.execute(
        f"""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_namespace WHERE nspname = 'auth') THEN
                {policies}
                {deny}
            END IF;
        END
        $$;
        """
    )


def downgrade() -> None:
    policies = "".join(
        f"""
                DROP POLICY IF EXISTS {name} ON public.{table};
                CREATE POLICY {name} ON public.{table}
                    FOR ALL USING ({predicate});"""
        for table, name, predicate in SELECT_POLICIES
    )
    op.execute(
        f"""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_namespace WHERE nspname = 'auth') THEN
                {policies}
            END IF;
        END
        $$;
        """
    )
    op.drop_column("users", "token_version")
