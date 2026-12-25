"""Typed profile fields for recruiter-ready structured filtering.

Revision ID: 0026_typed_profile
Revises: 0025_billing_plan
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0026_typed_profile"
down_revision: Union[str, None] = "0025_billing_plan"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_COLUMNS = [
    ("seniority", "VARCHAR(32)"),
    ("remote_preference", "VARCHAR(32)"),
    ("availability", "VARCHAR(32)"),
    ("comp_expectation", "VARCHAR(120)"),
    ("work_authorization", "VARCHAR(120)"),
    ("years_experience", "INTEGER"),
    ("primary_role", "VARCHAR(120)"),
]


def upgrade() -> None:
    for name, typ in _COLUMNS:
        op.execute(f"ALTER TABLE public.profiles ADD COLUMN IF NOT EXISTS {name} {typ}")


def downgrade() -> None:
    for name, _typ in _COLUMNS:
        op.execute(f"ALTER TABLE public.profiles DROP COLUMN IF EXISTS {name}")
