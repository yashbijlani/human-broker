"""Human approval before outreach, with an explicit auto-send preference.

Discoveries used to auto-dispatch as soon as the profile had been approved once, which
turned "find me ten people" into ten sent requests. They now come back as a draft the human
sends by hand unless `users.auto_send_outreach` is on. Existing drafts get the shorter
`awaiting_approval` status.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0010_outreach_approval"
down_revision: Union[str, None] = "0009_synthetic_profiles"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "auto_send_outreach", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
    )
    op.execute(
        "UPDATE pending_outreaches "
        "SET status = 'awaiting_approval' "
        "WHERE status = 'awaiting_profile_approval'"
    )


def downgrade() -> None:
    op.execute(
        "UPDATE pending_outreaches "
        "SET status = 'awaiting_profile_approval' "
        "WHERE status = 'awaiting_approval'"
    )
    op.drop_column("users", "auto_send_outreach")
