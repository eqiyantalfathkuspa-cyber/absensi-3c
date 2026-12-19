"""invalidate admin sessions after password changes

Revision ID: 20261219_0003
Revises: 20261219_0002
Create Date: 2026-12-19

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20261219_0003"
down_revision: Union[str, Sequence[str], None] = "20261219_0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "admins",
        sa.Column("password_version", sa.Integer(), nullable=False, server_default="1"),
    )


def downgrade() -> None:
    op.drop_column("admins", "password_version")
