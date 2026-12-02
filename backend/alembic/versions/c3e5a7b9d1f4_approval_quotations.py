"""Quotations on approval requests, and the order placed after approval.

Revision ID: c3e5a7b9d1f4
Revises: b7d4f6a8c2e1
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c3e5a7b9d1f4"
down_revision: Union[str, None] = "b7d4f6a8c2e1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "approval_quotations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("request_id", sa.Integer(), sa.ForeignKey("approval_requests.id", ondelete="CASCADE"), nullable=False),
        sa.Column("vendor_id", sa.Integer(), sa.ForeignKey("vendors.id", ondelete="SET NULL"), nullable=True),
        sa.Column("vendor_name", sa.String(255), nullable=False),
        sa.Column("amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False, server_default="INR"),
        sa.Column("valid_until", sa.Date(), nullable=True),
        sa.Column("delivery_days", sa.Integer(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("recorded_by", sa.String(255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("amount >= 0", name="ck_approval_quotations_amount"),
    )
    op.create_index("ix_approval_quotations_request_id", "approval_quotations", ["request_id"])
    op.add_column("approval_requests", sa.Column("quotation_requested_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("approval_requests", sa.Column("selected_quotation_id", sa.Integer(), nullable=True))
    op.add_column("approval_requests", sa.Column("order_placed_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("approval_requests", sa.Column("order_reference", sa.String(60), nullable=True))
    op.add_column("approval_requests", sa.Column("order_vendor_id", sa.Integer(), nullable=True))
    op.add_column("approval_requests", sa.Column("order_note", sa.Text(), nullable=True))
    op.add_column("approval_requests", sa.Column("ordered_by", sa.String(255), nullable=True))


def downgrade() -> None:
    for column in (
        "ordered_by", "order_note", "order_vendor_id", "order_reference",
        "order_placed_at", "selected_quotation_id", "quotation_requested_at",
    ):
        op.drop_column("approval_requests", column)
    op.drop_index("ix_approval_quotations_request_id", table_name="approval_quotations")
    op.drop_table("approval_quotations")
