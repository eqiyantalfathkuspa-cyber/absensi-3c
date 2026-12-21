"""add per-session QR signing secret

Revision ID: 20261221_0004
Revises: 20261219_0003
Create Date: 2026-12-21

"""
import secrets
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20261221_0004"
down_revision: Union[str, Sequence[str], None] = "20261219_0003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("sessions", sa.Column("qr_secret", sa.String(length=64), nullable=True))
    connection = op.get_bind()
    session_ids = connection.execute(sa.text("SELECT id FROM sessions")).scalars().all()
    for session_id in session_ids:
        connection.execute(
            sa.text("UPDATE sessions SET qr_secret = :secret WHERE id = :session_id"),
            {"secret": secrets.token_urlsafe(32), "session_id": session_id},
        )
    with op.batch_alter_table("sessions") as batch_op:
        batch_op.alter_column("qr_secret", existing_type=sa.String(length=64), nullable=False)


def downgrade() -> None:
    op.drop_column("sessions", "qr_secret")
