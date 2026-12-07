"""Profile pictures and human-first agent handles.

Avatars are stored in Postgres because the deployment's free tiers have no object storage.
Handles move from `first-<email hash>-agent` to the user's first name; collisions get a
numeric suffix, assigned in creation order so the result is stable.
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0016_avatars_and_handles"
down_revision = "0015_pending_defaults"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("avatar_version", sa.Integer(), nullable=False, server_default="0"),
    )
    op.create_table(
        "user_avatars",
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("content_type", sa.String(64), nullable=False),
        sa.Column("data", sa.LargeBinary(), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )

    # Handles: first name only, numbered on collision in creation order.
    op.execute(
        """
        WITH base AS (
            SELECT id,
                   COALESCE(
                       NULLIF(regexp_replace(lower(split_part(display_name, ' ', 1)),
                                             '[^a-z0-9]+', '', 'g'), ''),
                       'agent'
                   ) AS stem,
                   created_at
            FROM users
        ), ranked AS (
            SELECT id,
                   stem,
                   row_number() OVER (PARTITION BY stem ORDER BY created_at, id) AS rn
            FROM base
        )
        UPDATE users SET agent_handle =
            CASE WHEN ranked.rn = 1 THEN ranked.stem
                 ELSE ranked.stem || '-' || ranked.rn END
        FROM ranked
        WHERE users.id = ranked.id
        """
    )


def downgrade() -> None:
    op.drop_table("user_avatars")
    op.drop_column("users", "avatar_version")
