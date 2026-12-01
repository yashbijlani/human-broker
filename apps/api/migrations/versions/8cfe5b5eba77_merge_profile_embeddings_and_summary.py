"""merge profile embeddings and summary

Revision ID: 8cfe5b5eba77
Revises: 0005_profile_embeddings, 0005_profile_summary
Create Date: 2026-12-01 14:56:17.699631

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '8cfe5b5eba77'
down_revision: Union[str, None] = ('0005_profile_embeddings', '0005_profile_summary')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
