"""approval workflow: rules, requests and steps

Revision ID: b6e2d8f4a7c1
Revises: a5d1c7e9f3b6
Create Date: 2026-11-26 10:00:00.000000

Additive only: creates approval_rules, approval_requests and approval_steps with
their indexes. No existing table or row is changed. organization_id stays empty
for now; it is there so a later SaaS release can separate organisations.
Downgrade refuses while any of the three tables holds a row.
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "b6e2d8f4a7c1"
down_revision: Union[str, None] = "a5d1c7e9f3b6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TYPES = "'PROCUREMENT', 'REPLACEMENT', 'DISPOSAL', 'OTHER'"

TABLES = {
    "approval_rules": f"""
CREATE TABLE approval_rules (
    id               SERIAL PRIMARY KEY,
    organization_id  INTEGER       NULL,
    request_type     VARCHAR(20)   NOT NULL,
    name             VARCHAR(120)  NOT NULL,
    min_amount       NUMERIC(14,2) NULL,
    max_amount       NUMERIC(14,2) NULL,
    steps            JSONB         NOT NULL,
    active           BOOLEAN       NOT NULL DEFAULT TRUE,
    updated_by       VARCHAR(255)  NULL,
    created_at       TIMESTAMPTZ   NOT NULL DEFAULT NOW(),
    updated_at       TIMESTAMPTZ   NOT NULL DEFAULT NOW(),

    CONSTRAINT ck_approval_rules_type CHECK (request_type IN ({TYPES})),
    CONSTRAINT ck_approval_rules_amounts CHECK (
        min_amount IS NULL OR max_amount IS NULL OR min_amount <= max_amount
    )
)""",
    "approval_requests": f"""
CREATE TABLE approval_requests (
    id                    SERIAL PRIMARY KEY,
    organization_id       INTEGER       NULL,
    reference_no          VARCHAR(40)   NULL,
    request_type          VARCHAR(20)   NOT NULL,
    status                VARCHAR(20)   NOT NULL DEFAULT 'DRAFT',
    title                 VARCHAR(200)  NOT NULL,
    details               TEXT          NULL,
    asset_id              INTEGER       NULL REFERENCES assets (id),
    item_description      VARCHAR(300)  NULL,
    specifications        TEXT          NULL,
    quantity              INTEGER       NULL,
    estimated_cost        NUMERIC(14,2) NULL,
    currency              VARCHAR(3)    NOT NULL DEFAULT 'INR',
    vendor_ids            JSONB         NULL,
    rule_id               INTEGER       NULL,
    rule_snapshot         JSONB         NULL,
    current_step          INTEGER       NULL,
    round                 INTEGER       NOT NULL DEFAULT 0,
    requested_by_user_id  INTEGER       NULL REFERENCES users (id) ON DELETE SET NULL,
    requested_by_name     VARCHAR(255)  NOT NULL,
    requested_by_email    VARCHAR(255)  NOT NULL,
    submitted_at          TIMESTAMPTZ   NULL,
    decided_at            TIMESTAMPTZ   NULL,
    completed_at          TIMESTAMPTZ   NULL,
    completion_note       TEXT          NULL,
    created_at            TIMESTAMPTZ   NOT NULL DEFAULT NOW(),
    updated_at            TIMESTAMPTZ   NOT NULL DEFAULT NOW(),

    CONSTRAINT uq_approval_requests_reference_no UNIQUE (reference_no),
    CONSTRAINT ck_approval_requests_type CHECK (request_type IN ({TYPES})),
    CONSTRAINT ck_approval_requests_status CHECK (
        status IN ('DRAFT', 'PENDING', 'SENT_BACK', 'APPROVED', 'REJECTED', 'CANCELLED', 'COMPLETED')
    ),
    CONSTRAINT ck_approval_requests_cost CHECK (estimated_cost IS NULL OR estimated_cost >= 0)
)""",
    "approval_steps": """
CREATE TABLE approval_steps (
    id                 SERIAL PRIMARY KEY,
    request_id         INTEGER      NOT NULL REFERENCES approval_requests (id),
    round              INTEGER      NOT NULL DEFAULT 1,
    step_no            INTEGER      NOT NULL,
    label              VARCHAR(120) NOT NULL,
    approver_user_ids  JSONB        NOT NULL DEFAULT '[]'::jsonb,
    backup_user_ids    JSONB        NOT NULL DEFAULT '[]'::jsonb,
    time_limit_days    INTEGER      NOT NULL DEFAULT 2,
    status             VARCHAR(20)  NOT NULL DEFAULT 'WAITING',
    due_at             TIMESTAMPTZ  NULL,
    reminded_at        TIMESTAMPTZ  NULL,
    escalated_at       TIMESTAMPTZ  NULL,
    acted_by_user_id   INTEGER      NULL REFERENCES users (id) ON DELETE SET NULL,
    acted_by_name      VARCHAR(255) NULL,
    comment            TEXT         NULL,
    acted_at           TIMESTAMPTZ  NULL,
    created_at         TIMESTAMPTZ  NOT NULL DEFAULT NOW(),

    CONSTRAINT uq_approval_steps_round_step UNIQUE (request_id, round, step_no),
    CONSTRAINT ck_approval_steps_status CHECK (
        status IN ('WAITING', 'PENDING', 'APPROVED', 'REJECTED', 'SENT_BACK', 'CANCELLED')
    )
)""",
}

INDEXES = {
    "ix_approval_rules_organization_id": "CREATE INDEX ix_approval_rules_organization_id ON approval_rules (organization_id)",
    "ix_approval_rules_request_type": "CREATE INDEX ix_approval_rules_request_type ON approval_rules (request_type)",
    "ix_approval_requests_organization_id": (
        "CREATE INDEX ix_approval_requests_organization_id ON approval_requests (organization_id)"
    ),
    "ix_approval_requests_request_type": (
        "CREATE INDEX ix_approval_requests_request_type ON approval_requests (request_type)"
    ),
    "ix_approval_requests_status": "CREATE INDEX ix_approval_requests_status ON approval_requests (status)",
    "ix_approval_requests_requested_by_user_id": (
        "CREATE INDEX ix_approval_requests_requested_by_user_id ON approval_requests (requested_by_user_id)"
    ),
    "ix_approval_requests_asset_status": (
        "CREATE INDEX ix_approval_requests_asset_status ON approval_requests (asset_id, status)"
    ),
    "ix_approval_steps_request_id": "CREATE INDEX ix_approval_steps_request_id ON approval_steps (request_id)",
    "ix_approval_steps_due": "CREATE INDEX ix_approval_steps_due ON approval_steps (status, due_at)",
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
    for name in ("assets", "users"):
        if not _table(bind, name):
            raise RuntimeError(f"Cannot apply b6e2d8f4a7c1: table {name} is missing. The revision was not changed.")
    for name, ddl in TABLES.items():
        if _table(bind, name):
            raise RuntimeError(
                f"Cannot apply b6e2d8f4a7c1: table {name} already exists. Check it was not created by hand. "
                "The revision was not changed."
            )
        op.execute(sa.text(ddl))
    for ddl in INDEXES.values():
        op.execute(sa.text(ddl))
    op.execute(sa.text("COMMENT ON TABLE approval_requests IS 'Procurement, replacement, disposal and other requests waiting for or given approval.'"))


def downgrade() -> None:
    bind = op.get_bind()
    used = [
        name
        for name in TABLES
        if _table(bind, name) and bind.execute(sa.text(f"SELECT COUNT(*) FROM {name}")).scalar()
    ]
    if used:
        raise RuntimeError(
            "Refusing to downgrade b6e2d8f4a7c1: " + ", ".join(used) + " hold approval data. "
            "Dropping them would delete it."
        )
    for name in ("approval_steps", "approval_requests", "approval_rules"):
        if _table(bind, name):
            op.execute(sa.text(f"DROP TABLE {name}"))
