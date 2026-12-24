"""Record whether an employee uses a personal, client, or company device.

Revision ID: e3c7a1b9d4f2
Revises: a1b2c3d4e5f6
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "e3c7a1b9d4f2"
down_revision: Union[str, None] = "a1b2c3d4e5f6"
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
    if not _column_exists(bind, "employees", "work_device"):
        op.add_column("employees", sa.Column("work_device", sa.String(20), nullable=True))
    op.execute("ALTER TABLE employees DROP CONSTRAINT IF EXISTS ck_employees_work_device")
    op.create_check_constraint(
        "ck_employees_work_device",
        "employees",
        "work_device IS NULL OR work_device IN ('PERSONAL', 'CLIENT', 'COMPANY')",
    )


def downgrade() -> None:
    op.execute("ALTER TABLE employees DROP CONSTRAINT IF EXISTS ck_employees_work_device")
    bind = op.get_bind()
    if _column_exists(bind, "employees", "work_device"):
        op.drop_column("employees", "work_device")
