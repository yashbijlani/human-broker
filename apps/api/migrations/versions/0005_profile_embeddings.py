"""Profile embeddings for semantic recall (pgvector).

Revision ID: 0005_profile_embeddings
Revises: 0004_read_state_and_constraints
Create Date: 2026-12-01

One row per user. The vector dimension is read from `EMBEDDING_DIM` (default 1536) so the
column and the HNSW index stay consistent with the configured embedding model. Changing the
dimension later requires a new migration (and a re-embed).
"""
import os
from typing import Sequence, Union

from alembic import op

revision: str = "0005_profile_embeddings"
down_revision: Union[str, None] = "0004_read_state_and_constraints"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

DIM = int(os.getenv("EMBEDDING_DIM", "1536"))

DDL = [
    "CREATE EXTENSION IF NOT EXISTS vector",
    f"""
    CREATE TABLE IF NOT EXISTS public.profile_embeddings (
        user_id UUID PRIMARY KEY REFERENCES public.users(id) ON DELETE CASCADE,
        model VARCHAR(120) NOT NULL DEFAULT '',
        dim INTEGER NOT NULL DEFAULT {DIM},
        content_hash VARCHAR(64) NOT NULL DEFAULT '',
        embedding vector({DIM}) NOT NULL,
        updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )
    """,
    # HNSW needs pgvector >= 0.5.0. Fall back to a sequential scan (still correct, just slower)
    # on older installations instead of failing the deploy.
    """
    DO $$
    BEGIN
        CREATE INDEX IF NOT EXISTS ix_profile_embeddings_hnsw
        ON public.profile_embeddings USING hnsw (embedding vector_cosine_ops);
    EXCEPTION WHEN OTHERS THEN
        RAISE NOTICE 'HNSW index unavailable, semantic recall will scan: %', SQLERRM;
    END
    $$;
    """,
    # Backfill and the "recent profiles" top-up both order by updated_at.
    "CREATE INDEX IF NOT EXISTS ix_profiles_updated_at ON public.profiles(updated_at DESC)",
]

DOWNGRADE = [
    "DROP INDEX IF EXISTS public.ix_profiles_updated_at",
    "DROP INDEX IF EXISTS public.ix_profile_embeddings_hnsw",
    "DROP TABLE IF EXISTS public.profile_embeddings",
]


def upgrade() -> None:
    for statement in DDL:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
