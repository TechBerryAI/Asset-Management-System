"""Store the software version of each product.

Revision ID: b4e7c1a9d2f6
Revises: a8c2e4f6b1d3
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "b4e7c1a9d2f6"
down_revision: Union[str, None] = "a8c2e4f6b1d3"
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
    if not _column_exists(bind, "software_products", "version"):
        op.add_column("software_products", sa.Column("version", sa.String(100), nullable=True))


def downgrade() -> None:
    bind = op.get_bind()
    if _column_exists(bind, "software_products", "version"):
        op.drop_column("software_products", "version")
