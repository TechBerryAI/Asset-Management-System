"""AI spend: cost owner department and onboarded date on software subscriptions

Revision ID: e2b8f4d6a1c3
Revises: d1a7e3c5b9f2
Create Date: 2026-11-25 12:00:00.000000

Additive only: two nullable columns and one index on software_subscriptions.
Existing rows keep every value; the new columns start empty. Downgrade refuses
while either column holds data.
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "e2b8f4d6a1c3"
down_revision: Union[str, None] = "d1a7e3c5b9f2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = "software_subscriptions"
INDEX = "ix_software_subscriptions_cost_owner_department"


def _columns(bind) -> dict[str, str]:
    rows = bind.execute(
        sa.text(
            "SELECT column_name, data_type FROM information_schema.columns "
            "WHERE table_schema = 'public' AND table_name = :t"
        ),
        {"t": TABLE},
    )
    return {r[0]: r[1] for r in rows}


def _index(bind) -> bool:
    return (
        bind.execute(
            sa.text("SELECT 1 FROM pg_indexes WHERE schemaname = 'public' AND indexname = :n"), {"n": INDEX}
        ).first()
        is not None
    )


def upgrade() -> None:
    bind = op.get_bind()
    columns = _columns(bind)
    if not columns:
        raise RuntimeError(f"Cannot apply e2b8f4d6a1c3: {TABLE} does not exist. The revision was not changed.")
    expected = {"cost_owner_department": "character varying", "onboarded_on": "date"}
    for name, data_type in expected.items():
        if name in columns and columns[name] != data_type:
            raise RuntimeError(
                f"Cannot apply e2b8f4d6a1c3: {TABLE}.{name} has type {columns[name]}, expected {data_type}. "
                "The revision was not changed."
            )
    if "cost_owner_department" not in columns:
        op.add_column(TABLE, sa.Column("cost_owner_department", sa.String(100), nullable=True))
    if "onboarded_on" not in columns:
        op.add_column(TABLE, sa.Column("onboarded_on", sa.Date(), nullable=True))
    if not _index(bind):
        op.create_index(INDEX, TABLE, ["cost_owner_department"])


def downgrade() -> None:
    bind = op.get_bind()
    columns = _columns(bind)
    used = bind.execute(
        sa.text(
            f"SELECT COUNT(*) FROM {TABLE} WHERE "
            + " OR ".join(f"{c} IS NOT NULL" for c in ("cost_owner_department", "onboarded_on") if c in columns)
        )
    ).scalar() if {"cost_owner_department", "onboarded_on"} & set(columns) else 0
    if used:
        raise RuntimeError(
            f"Refusing to downgrade e2b8f4d6a1c3: {used} subscription(s) have a cost owner department or "
            "onboarded date. Dropping the columns would delete that data."
        )
    if _index(bind):
        op.drop_index(INDEX, table_name=TABLE)
    for name in ("onboarded_on", "cost_owner_department"):
        if name in columns:
            op.drop_column(TABLE, name)
