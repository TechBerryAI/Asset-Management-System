"""audit trail table (append-only) with the old timelines copied in

Revision ID: d1a7e3c5b9f2
Revises: c7e4a9b2f1d8
Create Date: 2026-11-25 10:00:00.000000

Additive only. Creates audit_log, the function and triggers that refuse UPDATE and
DELETE on it, and its indexes. Existing asset_history and software_history rows
are copied in (source 'legacy', one row each, never twice). The old tables are not
changed and keep working as before.

Downgrade refuses while audit_log holds any row that is not a legacy copy, because
dropping it would delete audit evidence.
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "d1a7e3c5b9f2"
down_revision: Union[str, None] = "c7e4a9b2f1d8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

REQUIRED_COLUMNS = (
    "id",
    "created_at",
    "entity_type",
    "entity_id",
    "asset_id",
    "action",
    "summary",
    "changes",
    "reason",
    "details",
    "actor_user_id",
    "actor_name",
    "actor_email",
    "source",
    "reference_no",
    "file_ids",
    "legacy_ref",
)

CREATE_TABLE = """
CREATE TABLE audit_log (
    id            BIGSERIAL PRIMARY KEY,
    created_at    TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    entity_type   VARCHAR(30)  NOT NULL,
    entity_id     INTEGER      NULL,
    asset_id      INTEGER      NULL,
    action        VARCHAR(60)  NOT NULL,
    summary       TEXT         NULL,
    changes       JSONB        NULL,
    reason        TEXT         NULL,
    details       JSONB        NULL,
    actor_user_id INTEGER      NULL,
    actor_name    VARCHAR(255) NULL,
    actor_email   VARCHAR(255) NULL,
    source        VARCHAR(20)  NOT NULL DEFAULT 'web',
    reference_no  VARCHAR(40)  NULL,
    file_ids      JSONB        NULL,
    legacy_ref    VARCHAR(60)  NULL,

    CONSTRAINT uq_audit_log_legacy_ref UNIQUE (legacy_ref),
    CONSTRAINT ck_audit_log_source CHECK (source IN ('web', 'system', 'tasqberry', 'email', 'legacy'))
)
"""

INDEXES = {
    "ix_audit_log_created_at": "CREATE INDEX ix_audit_log_created_at ON audit_log (created_at)",
    "ix_audit_log_asset_id": "CREATE INDEX ix_audit_log_asset_id ON audit_log (asset_id)",
    "ix_audit_log_asset_created": "CREATE INDEX ix_audit_log_asset_created ON audit_log (asset_id, created_at)",
    "ix_audit_log_entity": "CREATE INDEX ix_audit_log_entity ON audit_log (entity_type, entity_id)",
    "ix_audit_log_action": "CREATE INDEX ix_audit_log_action ON audit_log (action)",
    "ix_audit_log_actor_email": "CREATE INDEX ix_audit_log_actor_email ON audit_log (actor_email)",
    "ix_audit_log_reference_no": "CREATE INDEX ix_audit_log_reference_no ON audit_log (reference_no)",
}

FUNCTION = """
CREATE OR REPLACE FUNCTION prevent_audit_log_mutation()
RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION 'audit_log is append-only: rows cannot be changed or deleted';
END;
$$ LANGUAGE plpgsql
"""

TRIGGERS = {
    "trg_audit_log_no_update": (
        "CREATE TRIGGER trg_audit_log_no_update BEFORE UPDATE ON audit_log "
        "FOR EACH ROW EXECUTE PROCEDURE prevent_audit_log_mutation()"
    ),
    "trg_audit_log_no_delete": (
        "CREATE TRIGGER trg_audit_log_no_delete BEFORE DELETE ON audit_log "
        "FOR EACH ROW EXECUTE PROCEDURE prevent_audit_log_mutation()"
    ),
}

COPY_ASSET_HISTORY = """
INSERT INTO audit_log (
    created_at, entity_type, entity_id, asset_id, action, summary, details, reason,
    actor_user_id, actor_name, actor_email, source, legacy_ref
)
SELECT
    h.created_at, 'asset', h.asset_id, h.asset_id, h.action, h.description,
    h.metadata::jsonb, NULLIF(h.metadata::jsonb ->> 'reason', ''),
    u.id, h.performed_by, h.actor_email, 'legacy', 'asset_history:' || h.id
FROM asset_history h
LEFT JOIN users u ON u.email = h.actor_email
ORDER BY h.id
ON CONFLICT (legacy_ref) DO NOTHING
"""

COPY_SOFTWARE_HISTORY = """
INSERT INTO audit_log (
    created_at, entity_type, entity_id, asset_id, action, summary, details,
    actor_user_id, actor_name, actor_email, source, legacy_ref
)
SELECT
    s.created_at, 'software', s.product_id, NULL, s.action, s.description, s.metadata,
    u.id, s.performed_by, s.actor_email, 'legacy', 'software_history:' || s.id
FROM software_history s
LEFT JOIN users u ON u.email = s.actor_email
ORDER BY s.id
ON CONFLICT (legacy_ref) DO NOTHING
"""


def _exists(bind, sql: str, **params) -> bool:
    return bind.execute(sa.text(sql), params).first() is not None


def _table(bind, name: str) -> bool:
    return _exists(
        bind,
        "SELECT 1 FROM information_schema.tables WHERE table_schema = 'public' AND table_name = :name",
        name=name,
    )


def _columns(bind, table: str) -> set[str]:
    rows = bind.execute(
        sa.text(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = 'public' AND table_name = :table"
        ),
        {"table": table},
    )
    return {row[0] for row in rows}


def _index(bind, name: str) -> bool:
    return _exists(bind, "SELECT 1 FROM pg_indexes WHERE schemaname = 'public' AND indexname = :name", name=name)


def _trigger(bind, name: str) -> bool:
    return _exists(
        bind,
        """
        SELECT 1 FROM pg_trigger t
        JOIN pg_class c ON c.oid = t.tgrelid
        JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = 'public' AND c.relname = 'audit_log' AND t.tgname = :name AND NOT t.tgisinternal
        """,
        name=name,
    )


def upgrade() -> None:
    bind = op.get_bind()
    if _table(bind, "audit_log"):
        missing = [c for c in REQUIRED_COLUMNS if c not in _columns(bind, "audit_log")]
        if missing:
            raise RuntimeError(
                "Cannot apply d1a7e3c5b9f2: audit_log already exists without columns "
                + ", ".join(missing)
                + ". The revision was not changed."
            )
    else:
        op.execute(sa.text(CREATE_TABLE))
    for name, sql in INDEXES.items():
        if not _index(bind, name):
            op.execute(sa.text(sql))
    op.execute(sa.text(FUNCTION))
    for name, sql in TRIGGERS.items():
        if not _trigger(bind, name):
            op.execute(sa.text(sql))
    if _table(bind, "asset_history"):
        op.execute(sa.text(COPY_ASSET_HISTORY))
    if _table(bind, "software_history"):
        op.execute(sa.text(COPY_SOFTWARE_HISTORY))
    op.execute(
        sa.text(
            "COMMENT ON TABLE audit_log IS "
            "'Permanent audit trail: who, what, when, old and new value, why. Append-only.'"
        )
    )


def downgrade() -> None:
    bind = op.get_bind()
    if not _table(bind, "audit_log"):
        return
    kept = bind.execute(sa.text("SELECT COUNT(*) FROM audit_log WHERE source <> 'legacy'")).scalar() or 0
    if kept:
        raise RuntimeError(
            f"Refusing to downgrade d1a7e3c5b9f2: audit_log holds {kept} audit record(s) written by "
            "this release. Dropping the table would delete audit evidence. Export it first."
        )
    op.execute(sa.text("DROP TABLE audit_log"))
    op.execute(sa.text("DROP FUNCTION IF EXISTS prevent_audit_log_mutation()"))
