"""RLS for AI telemetry (owner-visible, never cross-account).

Revision ID: 0003_telemetry_rls
Revises: 0002_safety_and_handoff
Create Date: 2026-11-30
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0003_telemetry_rls"
down_revision: Union[str, None] = "0002_safety_and_handoff"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_namespace WHERE nspname = 'auth') THEN
                ALTER TABLE public.ai_invocations ENABLE ROW LEVEL SECURITY;
                DROP POLICY IF EXISTS ai_invocations_owner_policy ON public.ai_invocations;
                CREATE POLICY ai_invocations_owner_policy ON public.ai_invocations
                    FOR SELECT USING (auth.uid() = user_id);
            END IF;
        END
        $$;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_namespace WHERE nspname = 'auth') THEN
                DROP POLICY IF EXISTS ai_invocations_owner_policy ON public.ai_invocations;
                ALTER TABLE public.ai_invocations DISABLE ROW LEVEL SECURITY;
            END IF;
        END
        $$;
        """
    )
