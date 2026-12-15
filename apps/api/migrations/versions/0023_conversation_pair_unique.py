"""One conversation per pair (P0.6): merge duplicate threads, then unique pair index.

Existing duplicates (same user_a_id/user_b_id from different accepted requests)
are merged first: messages are repointed to the earliest conversation, then the
later rows are deleted. One statement per execute (asyncpg).
Revision ID: 0023_conversation_pair_unique
Revises: 0022_search_audit
Create Date: 2026-12-16
"""
from typing import Sequence, Union

from alembic import op


revision: str = "0023_conversation_pair_unique"
down_revision: Union[str, None] = "0022_search_audit"
branch_labels: Union[str, None] = None
depends_on: Union[str, None] = None


def upgrade() -> None:
    # 1. Repoint messages from duplicate threads to the earliest thread per pair.
    op.execute(
        """
        WITH ranked AS (
            SELECT id,
                   FIRST_VALUE(id) OVER (
                       PARTITION BY user_a_id, user_b_id
                       ORDER BY created_at, id
                   ) AS keeper_id
            FROM public.conversations
        )
        UPDATE public.conversation_messages m
        SET conversation_id = r.keeper_id
        FROM ranked r
        WHERE m.conversation_id = r.id AND r.id <> r.keeper_id
        """
    )
    # 2. Refresh last_message_at on the keepers from the merged messages.
    op.execute(
        """
        UPDATE public.conversations c
        SET last_message_at = (
            SELECT MAX(m.created_at)
            FROM public.conversation_messages m
            WHERE m.conversation_id = c.id
        )
        WHERE EXISTS (
            SELECT 1 FROM public.conversation_messages m WHERE m.conversation_id = c.id
        )
        """
    )
    # 3. Delete duplicate thread rows (earliest per pair survives).
    op.execute(
        """
        DELETE FROM public.conversations c
        USING (
            SELECT id,
                   ROW_NUMBER() OVER (
                       PARTITION BY user_a_id, user_b_id
                       ORDER BY created_at, id
                   ) AS rn
            FROM public.conversations
        ) r
        WHERE c.id = r.id AND r.rn > 1
        """
    )
    # 4. One thread per pair from now on.
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_conversations_pair "
        "ON public.conversations (user_a_id, user_b_id)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS public.uq_conversations_pair")
