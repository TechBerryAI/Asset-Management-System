"""Invoice import: due date and the tax lines as printed (CGST, SGST, IGST)

Revision ID: a9d4b7e1c3f5
Revises: f7a3c1e9b5d2
Create Date: 2026-12-03 12:00:00.000000

Additive only: four nullable columns on invoice_imports (due_date, cgst, sgst, igst). Existing imports keep
NULL there; their numbers are still in the `extracted` JSON as before. Each column is added only when it is
missing, so the revision can be applied twice or on a database that was built from schema.sql.
Downgrade refuses while any import holds a value in those columns, because dropping them would delete what
a reviewer confirmed or corrected.
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "a9d4b7e1c3f5"
down_revision: Union[str, None] = "f7a3c1e9b5d2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = "invoice_imports"
COLUMNS = (
    ("due_date", sa.Date()),
    ("cgst", sa.Numeric(14, 2)),
    ("sgst", sa.Numeric(14, 2)),
    ("igst", sa.Numeric(14, 2)),
)


def _have(bind) -> set[str]:
    inspector = sa.inspect(bind)
    return {c["name"] for c in inspector.get_columns(TABLE)} if inspector.has_table(TABLE) else set()


def upgrade() -> None:
    bind = op.get_bind()
    have = _have(bind)
    if not have:
        raise RuntimeError(f"Cannot apply a9d4b7e1c3f5: {TABLE} does not exist. The revision was not changed.")
    for name, kind in COLUMNS:
        if name not in have:
            op.add_column(TABLE, sa.Column(name, kind, nullable=True))


def downgrade() -> None:
    bind = op.get_bind()
    have = _have(bind)
    present = [name for name, _ in COLUMNS if name in have]
    if not present:
        return
    used = bind.execute(
        sa.text(f"SELECT COUNT(*) FROM {TABLE} WHERE " + " OR ".join(f"{name} IS NOT NULL" for name in present))
    ).scalar() or 0
    if used:
        raise RuntimeError(
            f"Refusing to downgrade a9d4b7e1c3f5: {used} invoice import(s) hold a due date or CGST/SGST/IGST value. "
            "Dropping the columns would delete what was read from the invoices or confirmed by a reviewer."
        )
    for name in present:
        op.drop_column(TABLE, name)
