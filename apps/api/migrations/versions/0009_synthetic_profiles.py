"""Synthetic background population support.

Adds `users.is_synthetic` so `run_seed` can seed a large, varied demo population
(`app/synthetic.py`) that is wiped by `reset-demo` like every demo account, but stays out
of the `/api/auth/demo-users` login picker.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0009_synthetic_profiles"
down_revision: Union[str, None] = "0008_security_hardening"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("is_synthetic", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column("users", "is_synthetic")
