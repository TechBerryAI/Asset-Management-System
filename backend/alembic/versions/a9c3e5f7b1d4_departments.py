"""User departments and department-aware approval chains.

Revision ID: a9c3e5f7b1d4
Revises: e1b5c9d3f7a2
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "a9c3e5f7b1d4"
down_revision: Union[str, None] = "e1b5c9d3f7a2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

DEPARTMENT_CHECK = "{col} IS NULL OR {col} IN ('Accounts', 'HR', 'Operations')"


def upgrade() -> None:
    op.add_column("users", sa.Column("department", sa.String(30), nullable=True))
    op.create_index("ix_users_department", "users", ["department"])
    op.create_check_constraint("ck_users_department", "users", DEPARTMENT_CHECK.format(col="department"))
    op.add_column("approval_rules", sa.Column("department", sa.String(30), nullable=True))
    op.create_check_constraint(
        "ck_approval_rules_department", "approval_rules", DEPARTMENT_CHECK.format(col="department")
    )
    op.add_column("approval_requests", sa.Column("department", sa.String(30), nullable=True))
    op.add_column("approval_steps", sa.Column("approver_department", sa.String(30), nullable=True))


def downgrade() -> None:
    op.drop_column("approval_steps", "approver_department")
    op.drop_column("approval_requests", "department")
    op.drop_constraint("ck_approval_rules_department", "approval_rules", type_="check")
    op.drop_column("approval_rules", "department")
    op.drop_constraint("ck_users_department", "users", type_="check")
    op.drop_index("ix_users_department", table_name="users")
    op.drop_column("users", "department")
