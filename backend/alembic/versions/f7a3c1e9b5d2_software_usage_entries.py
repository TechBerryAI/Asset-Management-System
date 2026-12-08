"""Monthly usage entries for usage-based software plans (AI spend)

Revision ID: f7a3c1e9b5d2
Revises: e6b8c0d2f4a7
Create Date: 2026-12-02 18:00:00.000000

Additive only: one new table, software_usage_entries, with one row per usage-based plan
per month (what was billed that month). Nothing existing is changed. Downgrade refuses
while the table holds rows, because dropping it would delete spend that people recorded.
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "f7a3c1e9b5d2"
down_revision: Union[str, None] = "e6b8c0d2f4a7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = "software_usage_entries"


def _exists(bind) -> bool:
    return sa.inspect(bind).has_table(TABLE)


def upgrade() -> None:
    bind = op.get_bind()
    if not sa.inspect(bind).has_table("software_subscriptions"):
        raise RuntimeError(
            "Cannot apply f7a3c1e9b5d2: software_subscriptions does not exist. The revision was not changed."
        )
    if _exists(bind):
        return
    op.create_table(
        TABLE,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("subscription_id", sa.Integer(), nullable=False),
        sa.Column("period", sa.Date(), nullable=False),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("recorded_by", sa.String(255), nullable=True),
        sa.Column("actor_email", sa.String(255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("NOW()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("NOW()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["subscription_id"],
            ["software_subscriptions.id"],
            name="fk_software_usage_entries_subscription",
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint("subscription_id", "period", name="uq_software_usage_entries_subscription_period"),
        sa.CheckConstraint("amount >= 0", name="ck_software_usage_entries_amount"),
        sa.CheckConstraint("EXTRACT(DAY FROM period) = 1", name="ck_software_usage_entries_first_of_month"),
    )
    op.create_index("ix_software_usage_entries_period", TABLE, ["period"])
    op.execute(
        f"COMMENT ON TABLE {TABLE} IS 'What a usage-based software plan (API, pay as you go) was billed each month.'"
    )


def downgrade() -> None:
    bind = op.get_bind()
    if not _exists(bind):
        return
    rows = bind.execute(sa.text(f"SELECT COUNT(*) FROM {TABLE}")).scalar() or 0
    if rows:
        raise RuntimeError(
            f"Refusing to downgrade f7a3c1e9b5d2: {TABLE} holds {rows} monthly usage "
            f"{'entry' if rows == 1 else 'entries'}. Dropping the table would delete that spend history."
        )
    op.drop_index("ix_software_usage_entries_period", table_name=TABLE)
    op.drop_table(TABLE)
