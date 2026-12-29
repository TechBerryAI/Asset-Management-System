"""Keep history when an employee is removed from the register.

Revision ID: c5d8e2f1a7b4
Revises: b4e7c1a9d2f6
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c5d8e2f1a7b4"
down_revision: Union[str, None] = "b4e7c1a9d2f6"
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
    if not _column_exists(bind, "employees", "removed_at"):
        op.add_column("employees", sa.Column("removed_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    bind = op.get_bind()
    if _column_exists(bind, "employees", "removed_at"):
        op.drop_column("employees", "removed_at")
