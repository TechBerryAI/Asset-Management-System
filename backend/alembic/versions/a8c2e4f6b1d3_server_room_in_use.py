"""Record whether a server-room asset is currently in use.

Revision ID: a8c2e4f6b1d3
Revises: f1a8c3e7b2d4
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "a8c2e4f6b1d3"
down_revision: Union[str, None] = "f1a8c3e7b2d4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _column_exists(bind, table: str, column: str) -> bool:
    return (
        bind.execute(
            sa.text(
                """
                SELECT 1
                FROM information_schema.columns
                WHERE table_schema = 'public' AND table_name = :table AND column_name = :column
                """
            ),
            {"table": table, "column": column},
        ).first()
        is not None
    )


def upgrade() -> None:
    bind = op.get_bind()
    if not _column_exists(bind, "assets", "server_room_in_use"):
        op.add_column(
            "assets",
            sa.Column("server_room_in_use", sa.Boolean(), nullable=False, server_default=sa.false()),
        )
        op.execute("UPDATE assets SET server_room_in_use = TRUE WHERE in_server_room IS TRUE")


def downgrade() -> None:
    bind = op.get_bind()
    if _column_exists(bind, "assets", "server_room_in_use"):
        op.drop_column("assets", "server_room_in_use")
