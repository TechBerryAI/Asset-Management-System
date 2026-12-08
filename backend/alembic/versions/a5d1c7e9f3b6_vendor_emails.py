"""vendor email fields, email templates and the email outbox

Revision ID: a5d1c7e9f3b6
Revises: f3c9a5e7b2d4
Create Date: 2026-11-25 16:00:00.000000

Additive only: four nullable columns on vendors (existing vendors keep every value),
and two new tables. Downgrade refuses while the new tables or columns hold data.
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "a5d1c7e9f3b6"
down_revision: Union[str, None] = "f3c9a5e7b2d4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

VENDOR_COLUMNS = {
    "repair_email": ("character varying", "ALTER TABLE vendors ADD COLUMN repair_email VARCHAR(255) NULL"),
    "sales_email": ("character varying", "ALTER TABLE vendors ADD COLUMN sales_email VARCHAR(255) NULL"),
    "cc_emails": ("text", "ALTER TABLE vendors ADD COLUMN cc_emails TEXT NULL"),
    "expected_reply_days": ("integer", "ALTER TABLE vendors ADD COLUMN expected_reply_days INTEGER NULL"),
}

TABLES = {
    "email_templates": """
CREATE TABLE email_templates (
    id          SERIAL PRIMARY KEY,
    code        VARCHAR(40)  NOT NULL,
    name        VARCHAR(120) NOT NULL,
    subject     VARCHAR(300) NOT NULL,
    body        TEXT         NOT NULL,
    active      BOOLEAN      NOT NULL DEFAULT TRUE,
    updated_by  VARCHAR(255) NULL,
    created_at  TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at  TIMESTAMPTZ  NOT NULL DEFAULT NOW(),

    CONSTRAINT uq_email_templates_code UNIQUE (code)
)""",
    "email_outbox": """
CREATE TABLE email_outbox (
    id                   SERIAL PRIMARY KEY,
    reference_no         VARCHAR(40)  NULL,
    template_code        VARCHAR(40)  NULL,
    kind                 VARCHAR(20)  NOT NULL DEFAULT 'ORIGINAL',
    to_addrs             TEXT         NOT NULL,
    cc_addrs             TEXT         NULL,
    subject              VARCHAR(300) NOT NULL,
    body                 TEXT         NOT NULL,
    attachment_file_ids  JSONB        NULL,
    related_type         VARCHAR(30)  NULL,
    related_id           INTEGER      NULL,
    asset_id             INTEGER      NULL,
    vendor_id            INTEGER      NULL REFERENCES vendors (id),
    parent_id            INTEGER      NULL REFERENCES email_outbox (id),
    status               VARCHAR(20)  NOT NULL DEFAULT 'QUEUED',
    attempts             INTEGER      NOT NULL DEFAULT 0,
    last_error           TEXT         NULL,
    next_attempt_at      TIMESTAMPTZ  NULL,
    sent_at              TIMESTAMPTZ  NULL,
    expects_reply        BOOLEAN      NOT NULL DEFAULT FALSE,
    reminder_count       INTEGER      NOT NULL DEFAULT 0,
    next_reminder_at     TIMESTAMPTZ  NULL,
    replied_at           TIMESTAMPTZ  NULL,
    replied_by           VARCHAR(255) NULL,
    escalated_at         TIMESTAMPTZ  NULL,
    created_by           VARCHAR(255) NULL,
    created_by_email     VARCHAR(255) NULL,
    created_at           TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at           TIMESTAMPTZ  NOT NULL DEFAULT NOW(),

    CONSTRAINT ck_email_outbox_status CHECK (status IN ('QUEUED', 'SENT', 'FAILED', 'CANCELLED')),
    CONSTRAINT ck_email_outbox_kind CHECK (kind IN ('ORIGINAL', 'REMINDER', 'ESCALATION', 'ALERT', 'TEST'))
)""",
}

INDEXES = {
    "ix_email_outbox_reference_no": "CREATE INDEX ix_email_outbox_reference_no ON email_outbox (reference_no)",
    "ix_email_outbox_related": "CREATE INDEX ix_email_outbox_related ON email_outbox (related_type, related_id)",
    "ix_email_outbox_due": "CREATE INDEX ix_email_outbox_due ON email_outbox (status, next_attempt_at)",
    "ix_email_outbox_reminder": "CREATE INDEX ix_email_outbox_reminder ON email_outbox (next_reminder_at)",
    "ix_email_outbox_asset_id": "CREATE INDEX ix_email_outbox_asset_id ON email_outbox (asset_id)",
    "ix_email_outbox_vendor_id": "CREATE INDEX ix_email_outbox_vendor_id ON email_outbox (vendor_id)",
}


def _columns(bind, table: str) -> dict[str, str]:
    rows = bind.execute(
        sa.text(
            "SELECT column_name, data_type FROM information_schema.columns "
            "WHERE table_schema = 'public' AND table_name = :t"
        ),
        {"t": table},
    )
    return {r[0]: r[1] for r in rows}


def _table(bind, name: str) -> bool:
    return bool(_columns(bind, name))


def upgrade() -> None:
    bind = op.get_bind()
    existing = _columns(bind, "vendors")
    if not existing:
        raise RuntimeError("Cannot apply a5d1c7e9f3b6: table vendors is missing. The revision was not changed.")
    for name, (data_type, ddl) in VENDOR_COLUMNS.items():
        if name in existing:
            if existing[name] != data_type:
                raise RuntimeError(
                    f"Cannot apply a5d1c7e9f3b6: vendors.{name} has type {existing[name]}, expected {data_type}. "
                    "The revision was not changed."
                )
            continue
        op.execute(sa.text(ddl))
    for name, ddl in TABLES.items():
        if _table(bind, name):
            raise RuntimeError(
                f"Cannot apply a5d1c7e9f3b6: table {name} already exists. The revision was not changed."
            )
        op.execute(sa.text(ddl))
    for ddl in INDEXES.values():
        op.execute(sa.text(ddl))


def downgrade() -> None:
    bind = op.get_bind()
    blockers = []
    for name in TABLES:
        if _table(bind, name) and bind.execute(sa.text(f"SELECT COUNT(*) FROM {name}")).scalar():
            blockers.append(f"{name} has rows")
    existing = _columns(bind, "vendors")
    filled = [c for c in VENDOR_COLUMNS if c in existing]
    if filled:
        count = bind.execute(
            sa.text("SELECT COUNT(*) FROM vendors WHERE " + " OR ".join(f"{c} IS NOT NULL" for c in filled))
        ).scalar()
        if count:
            blockers.append(f"{count} vendor(s) have email settings")
    if blockers:
        raise RuntimeError(
            "Refusing to downgrade a5d1c7e9f3b6: " + "; ".join(blockers) + ". Dropping them would delete that data."
        )
    for name in ("email_outbox", "email_templates"):
        if _table(bind, name):
            op.execute(sa.text(f"DROP TABLE {name}"))
    for name in filled:
        op.execute(sa.text(f"ALTER TABLE vendors DROP COLUMN {name}"))
