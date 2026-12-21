"""add per-course first system meeting number

Revision ID: 20261222_0005
Revises: 20261221_0004
Create Date: 2026-12-22

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20261222_0005"
down_revision: Union[str, Sequence[str], None] = "20261221_0004"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "courses",
        sa.Column("first_meeting_no", sa.Integer(), server_default=sa.text("1"), nullable=False),
    )
    with op.batch_alter_table("courses") as batch_op:
        batch_op.create_check_constraint(
            "ck_courses_first_meeting_no",
            "first_meeting_no >= 1",
        )


def downgrade() -> None:
    with op.batch_alter_table("courses") as batch_op:
        batch_op.drop_constraint("ck_courses_first_meeting_no", type_="check")
        batch_op.drop_column("first_meeting_no")
