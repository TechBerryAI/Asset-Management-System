"""IT Admin department and user designations (CEO).

Revision ID: b7d4f6a8c2e1
Revises: a9c3e5f7b1d4
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "b7d4f6a8c2e1"
down_revision: Union[str, None] = "a9c3e5f7b1d4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

OLD = "{col} IS NULL OR {col} IN ('Accounts', 'HR', 'Operations')"
NEW = "{col} IS NULL OR {col} IN ('Accounts', 'HR', 'Operations', 'IT Admin')"


def _swap(check: str) -> None:
    for table, name in (("users", "ck_users_department"), ("approval_rules", "ck_approval_rules_department")):
        op.drop_constraint(name, table, type_="check")
        op.create_check_constraint(name, table, check.format(col="department"))


def upgrade() -> None:
    _swap(NEW)
    op.add_column("users", sa.Column("designation", sa.String(60), nullable=True))
    op.add_column("approval_steps", sa.Column("approver_designation", sa.String(60), nullable=True))


def downgrade() -> None:
    op.drop_column("approval_steps", "approver_designation")
    op.drop_column("users", "designation")
    # Accounts that moved to IT Admin have no place in the old list: clear them first.
    op.execute("UPDATE users SET department = NULL WHERE department = 'IT Admin'")
    op.execute("UPDATE approval_rules SET department = NULL WHERE department = 'IT Admin'")
    _swap(OLD)
