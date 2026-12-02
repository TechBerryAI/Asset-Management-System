"""asset tickets, ticket comments and the integration event log (TasQBerry)

Revision ID: c8f4a2e6b9d3
Revises: b6e2d8f4a7c1
Create Date: 2026-11-26 12:00:00.000000

Additive only: three new tables and their indexes. No existing table or row is
changed. Downgrade refuses while any of them holds a row.
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c8f4a2e6b9d3"
down_revision: Union[str, None] = "b6e2d8f4a7c1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLES = {
    "asset_tickets": """
CREATE TABLE asset_tickets (
    id                   SERIAL PRIMARY KEY,
    organization_id      INTEGER      NULL,
    ticket_no            VARCHAR(40)  NULL,
    source               VARCHAR(20)  NOT NULL DEFAULT 'MANUAL',
    external_system      VARCHAR(30)  NULL,
    external_ticket_id   VARCHAR(100) NULL,
    external_url         VARCHAR(500) NULL,
    external_status      VARCHAR(30)  NULL,
    asset_id             INTEGER      NULL REFERENCES assets (id),
    employee_id          INTEGER      NULL REFERENCES employees (id),
    reporter_code        VARCHAR(50)  NULL,
    reporter_name        VARCHAR(255) NULL,
    asset_code_hint      VARCHAR(50)  NULL,
    serial_hint          VARCHAR(100) NULL,
    title                VARCHAR(300) NOT NULL,
    description          TEXT         NULL,
    priority             VARCHAR(20)  NOT NULL DEFAULT 'NORMAL',
    external_priority    VARCHAR(10)  NULL,
    status               VARCHAR(30)  NOT NULL DEFAULT 'NEW',
    needs_asset_match    BOOLEAN      NOT NULL DEFAULT FALSE,
    match_method         VARCHAR(30)  NULL,
    assigned_to_user_id  INTEGER      NULL REFERENCES users (id) ON DELETE SET NULL,
    repair_id            INTEGER      NULL REFERENCES asset_repairs (id),
    approval_request_id  INTEGER      NULL REFERENCES approval_requests (id),
    resolution           TEXT         NULL,
    resolved_at          TIMESTAMPTZ  NULL,
    closed_at            TIMESTAMPTZ  NULL,
    created_by           VARCHAR(255) NULL,
    created_at           TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at           TIMESTAMPTZ  NOT NULL DEFAULT NOW(),

    CONSTRAINT uq_asset_tickets_ticket_no UNIQUE (ticket_no),
    CONSTRAINT uq_asset_tickets_external UNIQUE (external_system, external_ticket_id),
    CONSTRAINT ck_asset_tickets_status CHECK (
        status IN ('NEW', 'UNDER_DIAGNOSIS', 'SENT_TO_VENDOR', 'IN_REPAIR', 'WAITING_APPROVAL', 'RESOLVED', 'CLOSED')
    ),
    CONSTRAINT ck_asset_tickets_priority CHECK (priority IN ('LOW', 'NORMAL', 'HIGH', 'CRITICAL'))
)""",
    "asset_ticket_comments": """
CREATE TABLE asset_ticket_comments (
    id                   SERIAL PRIMARY KEY,
    ticket_id            INTEGER      NOT NULL REFERENCES asset_tickets (id),
    source               VARCHAR(20)  NOT NULL,
    external_comment_id  VARCHAR(100) NULL,
    author_name          VARCHAR(255) NULL,
    body                 TEXT         NOT NULL,
    created_at           TIMESTAMPTZ  NOT NULL DEFAULT NOW(),

    CONSTRAINT uq_asset_ticket_comments_external UNIQUE (ticket_id, external_comment_id)
)""",
    "integration_events": """
CREATE TABLE integration_events (
    id                  SERIAL PRIMARY KEY,
    organization_id     INTEGER      NULL,
    system              VARCHAR(30)  NOT NULL,
    direction           VARCHAR(3)   NOT NULL,
    event_type          VARCHAR(60)  NOT NULL,
    event_id            VARCHAR(120) NULL,
    external_ticket_id  VARCHAR(100) NULL,
    ticket_id           INTEGER      NULL REFERENCES asset_tickets (id),
    payload             JSONB        NULL,
    status              VARCHAR(20)  NOT NULL,
    attempts            INTEGER      NOT NULL DEFAULT 0,
    last_error          TEXT         NULL,
    next_attempt_at     TIMESTAMPTZ  NULL,
    processed_at        TIMESTAMPTZ  NULL,
    created_at          TIMESTAMPTZ  NOT NULL DEFAULT NOW(),

    CONSTRAINT ck_integration_events_direction CHECK (direction IN ('IN', 'OUT')),
    CONSTRAINT ck_integration_events_status CHECK (
        status IN ('RECEIVED', 'PROCESSED', 'DUPLICATE', 'REJECTED', 'FAILED', 'QUEUED', 'HELD', 'SENT')
    )
)""",
}

INDEXES = {
    "ix_asset_tickets_organization_id": "CREATE INDEX ix_asset_tickets_organization_id ON asset_tickets (organization_id)",
    "ix_asset_tickets_asset_id": "CREATE INDEX ix_asset_tickets_asset_id ON asset_tickets (asset_id)",
    "ix_asset_tickets_employee_id": "CREATE INDEX ix_asset_tickets_employee_id ON asset_tickets (employee_id)",
    "ix_asset_tickets_status": "CREATE INDEX ix_asset_tickets_status ON asset_tickets (status)",
    "ix_asset_tickets_status_match": "CREATE INDEX ix_asset_tickets_status_match ON asset_tickets (status, needs_asset_match)",
    "ix_asset_ticket_comments_ticket_id": "CREATE INDEX ix_asset_ticket_comments_ticket_id ON asset_ticket_comments (ticket_id)",
    "ix_integration_events_ticket_id": "CREATE INDEX ix_integration_events_ticket_id ON integration_events (ticket_id)",
    "ix_integration_events_due": "CREATE INDEX ix_integration_events_due ON integration_events (status, next_attempt_at)",
    "ix_integration_events_system_ticket": (
        "CREATE INDEX ix_integration_events_system_ticket ON integration_events (system, external_ticket_id)"
    ),
    # One row per inbound event: a webhook delivered twice is recorded once.
    "uq_integration_events_inbound": (
        "CREATE UNIQUE INDEX uq_integration_events_inbound ON integration_events (system, event_id) "
        "WHERE direction = 'IN' AND event_id IS NOT NULL"
    ),
}


def _table(bind, name: str) -> bool:
    return (
        bind.execute(
            sa.text("SELECT 1 FROM information_schema.tables WHERE table_schema = 'public' AND table_name = :n"),
            {"n": name},
        ).first()
        is not None
    )


def upgrade() -> None:
    bind = op.get_bind()
    for name in ("assets", "employees", "users", "asset_repairs", "approval_requests"):
        if not _table(bind, name):
            raise RuntimeError(f"Cannot apply c8f4a2e6b9d3: table {name} is missing. The revision was not changed.")
    for name, ddl in TABLES.items():
        if _table(bind, name):
            raise RuntimeError(f"Cannot apply c8f4a2e6b9d3: table {name} already exists. The revision was not changed.")
        op.execute(sa.text(ddl))
    for ddl in INDEXES.values():
        op.execute(sa.text(ddl))


def downgrade() -> None:
    bind = op.get_bind()
    used = [n for n in TABLES if _table(bind, n) and bind.execute(sa.text(f"SELECT COUNT(*) FROM {n}")).scalar()]
    if used:
        raise RuntimeError(
            "Refusing to downgrade c8f4a2e6b9d3: " + ", ".join(used) + " hold ticket or integration data."
        )
    for name in ("integration_events", "asset_ticket_comments", "asset_tickets"):
        if _table(bind, name):
            op.execute(sa.text(f"DROP TABLE {name}"))
