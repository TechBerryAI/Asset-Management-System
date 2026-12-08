"""Remember who sent each email, so a failed send is reported to that person only.

Revision ID: e6b8c0d2f4a7
Revises: d4f6a8c0e2b5
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "e6b8c0d2f4a7"
down_revision: Union[str, None] = "d4f6a8c0e2b5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("email_outbox", sa.Column("created_by_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True))
    op.create_index("ix_email_outbox_created_by_user_id", "email_outbox", ["created_by_user_id"])
    op.add_column("email_outbox", sa.Column("failure_alerted_at", sa.DateTime(timezone=True), nullable=True))
    # Emails sent before this revision only kept the sender's address: match it to the account.
    op.execute(
        "UPDATE email_outbox o SET created_by_user_id = u.id FROM users u "
        "WHERE o.created_by_user_id IS NULL AND o.created_by_email IS NOT NULL AND lower(u.email) = lower(o.created_by_email)"
    )
    # Emails that already failed were handled by the old rule; never alert about them afterwards.
    op.execute("UPDATE email_outbox SET failure_alerted_at = COALESCE(updated_at, now()) WHERE status = 'FAILED'")


def downgrade() -> None:
    op.drop_column("email_outbox", "failure_alerted_at")
    op.drop_index("ix_email_outbox_created_by_user_id", table_name="email_outbox")
    op.drop_column("email_outbox", "created_by_user_id")
