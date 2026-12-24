"""Record which assets are kept in the server room.

Revision ID: f1a8c3e7b2d4
Revises: e3c7a1b9d4f2
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "f1a8c3e7b2d4"
down_revision: Union[str, None] = "e3c7a1b9d4f2"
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


HISTORY_ACTIONS = (
    "'PURCHASED', 'RECEIVED', 'ADDED_TO_INVENTORY', 'ASSIGNED', 'RETURNED', 'REASSIGNED', "
    "'SENT_FOR_REPAIR', 'RECEIVED_FROM_REPAIR', 'REPAIR_CANCELLED', 'DUMPED', 'LOST', 'FOUND', "
    "'UPDATED', 'HEALTH_CHANGED', 'PHOTO_OVERRIDE', 'SERVER_ROOM_ASSIGNED', 'SERVER_ROOM_REMOVED'"
)
HISTORY_ACTIONS_BEFORE = (
    "'PURCHASED', 'RECEIVED', 'ADDED_TO_INVENTORY', 'ASSIGNED', 'RETURNED', 'REASSIGNED', "
    "'SENT_FOR_REPAIR', 'RECEIVED_FROM_REPAIR', 'REPAIR_CANCELLED', 'DUMPED', 'LOST', 'FOUND', "
    "'UPDATED', 'HEALTH_CHANGED', 'PHOTO_OVERRIDE'"
)


def _history_rule(bind) -> str | None:
    return bind.execute(
        sa.text("SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = 'ck_asset_history_action'")
    ).scalar()


def _replace_history_rule(actions: str) -> None:
    op.execute("ALTER TABLE asset_history DROP CONSTRAINT IF EXISTS ck_asset_history_action")
    op.execute(f"ALTER TABLE asset_history ADD CONSTRAINT ck_asset_history_action CHECK (action IN ({actions}))")


def upgrade() -> None:
    bind = op.get_bind()
    if not _column_exists(bind, "assets", "in_server_room"):
        op.add_column(
            "assets",
            sa.Column("in_server_room", sa.Boolean(), nullable=False, server_default=sa.false()),
        )
    rule = _history_rule(bind)
    if rule is not None and "SERVER_ROOM_ASSIGNED" not in rule:
        _replace_history_rule(HISTORY_ACTIONS)


def downgrade() -> None:
    bind = op.get_bind()
    rule = _history_rule(bind)
    if rule is not None and "SERVER_ROOM_ASSIGNED" in rule:
        _replace_history_rule(HISTORY_ACTIONS_BEFORE)
    if _column_exists(bind, "assets", "in_server_room"):
        op.drop_column("assets", "in_server_room")
