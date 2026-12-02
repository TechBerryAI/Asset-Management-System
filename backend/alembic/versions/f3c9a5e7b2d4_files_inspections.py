"""shared file store, asset condition inspections, app settings

Revision ID: f3c9a5e7b2d4
Revises: e2b8f4d6a1c3
Create Date: 2026-11-25 14:00:00.000000

Additive only: creates files, asset_inspections and app_settings with their
indexes and guard triggers. No existing table or row is changed.
Downgrade refuses while any of the three tables holds a row.
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "f3c9a5e7b2d4"
down_revision: Union[str, None] = "e2b8f4d6a1c3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLES = {
    "files": """
CREATE TABLE files (
    id                 SERIAL PRIMARY KEY,
    entity_type        VARCHAR(30)  NOT NULL,
    entity_id          INTEGER      NULL,
    label              VARCHAR(60)  NULL,
    file_name          VARCHAR(255) NOT NULL,
    content_type       VARCHAR(100) NOT NULL,
    size_bytes         INTEGER      NOT NULL,
    checksum_sha256    VARCHAR(64)  NOT NULL,
    storage_key        VARCHAR(120) NOT NULL,
    width              INTEGER      NULL,
    height             INTEGER      NULL,
    file_data          BYTEA        NOT NULL,
    thumbnail_data     BYTEA        NULL,
    uploaded_by        VARCHAR(255) NULL,
    uploaded_by_email  VARCHAR(255) NULL,
    uploaded_at        TIMESTAMPTZ  NOT NULL DEFAULT NOW(),

    CONSTRAINT uq_files_storage_key UNIQUE (storage_key),
    CONSTRAINT ck_files_size CHECK (size_bytes > 0)
)""",
    "asset_inspections": """
CREATE TABLE asset_inspections (
    id                  SERIAL PRIMARY KEY,
    asset_id            INTEGER      NOT NULL REFERENCES assets (id),
    stage               VARCHAR(30)  NOT NULL,
    related_type        VARCHAR(20)  NULL,
    related_id          INTEGER      NULL,
    checklist           JSONB        NOT NULL DEFAULT '{}'::jsonb,
    overall_condition   VARCHAR(30)  NOT NULL,
    notes               TEXT         NULL,
    employee_id         INTEGER      NULL REFERENCES employees (id),
    photo_count         INTEGER      NOT NULL DEFAULT 0,
    inspected_by        VARCHAR(255) NULL,
    inspected_by_email  VARCHAR(255) NULL,
    inspected_at        TIMESTAMPTZ  NOT NULL DEFAULT NOW(),

    CONSTRAINT ck_asset_inspections_stage CHECK (
        stage IN ('ISSUE', 'RETURN', 'REPAIR_DISPATCH', 'REPAIR_RECEIVED', 'DISPOSAL')
    ),
    CONSTRAINT ck_asset_inspections_condition CHECK (
        overall_condition IN ('Good', 'Minor wear', 'Damaged', 'Beyond repair')
    )
)""",
    "app_settings": """
CREATE TABLE app_settings (
    key         VARCHAR(80)  PRIMARY KEY,
    value       JSONB        NOT NULL,
    updated_by  VARCHAR(255) NULL,
    updated_at  TIMESTAMPTZ  NOT NULL DEFAULT NOW()
)""",
}

INDEXES = {
    "ix_files_entity": "CREATE INDEX ix_files_entity ON files (entity_type, entity_id)",
    "ix_files_checksum_sha256": "CREATE INDEX ix_files_checksum_sha256 ON files (checksum_sha256)",
    "ix_asset_inspections_asset_id": "CREATE INDEX ix_asset_inspections_asset_id ON asset_inspections (asset_id)",
    "ix_asset_inspections_asset_time": (
        "CREATE INDEX ix_asset_inspections_asset_time ON asset_inspections (asset_id, inspected_at)"
    ),
}

FUNCTIONS = (
    """
CREATE OR REPLACE FUNCTION guard_files()
RETURNS TRIGGER AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF OLD.entity_type = 'inspection' THEN
            RAISE EXCEPTION 'inspection photos are never deleted';
        END IF;
        RETURN OLD;
    END IF;
    IF NEW.file_data IS DISTINCT FROM OLD.file_data
       OR NEW.checksum_sha256 IS DISTINCT FROM OLD.checksum_sha256
       OR NEW.storage_key IS DISTINCT FROM OLD.storage_key THEN
        RAISE EXCEPTION 'a stored file cannot be changed; upload a new one';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql
""",
    """
CREATE OR REPLACE FUNCTION guard_asset_inspections()
RETURNS TRIGGER AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'asset inspections are never deleted';
    END IF;
    IF OLD.related_id IS NOT NULL
       OR NEW.asset_id IS DISTINCT FROM OLD.asset_id
       OR NEW.stage IS DISTINCT FROM OLD.stage
       OR NEW.checklist IS DISTINCT FROM OLD.checklist
       OR NEW.overall_condition IS DISTINCT FROM OLD.overall_condition
       OR NEW.notes IS DISTINCT FROM OLD.notes
       OR NEW.employee_id IS DISTINCT FROM OLD.employee_id
       OR NEW.photo_count IS DISTINCT FROM OLD.photo_count
       OR NEW.inspected_by IS DISTINCT FROM OLD.inspected_by
       OR NEW.inspected_by_email IS DISTINCT FROM OLD.inspected_by_email
       OR NEW.inspected_at IS DISTINCT FROM OLD.inspected_at THEN
        RAISE EXCEPTION 'an inspection cannot be changed; record a new one';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql
""",
)

TRIGGERS = {
    ("files", "trg_files_guard"): (
        "CREATE TRIGGER trg_files_guard BEFORE UPDATE OR DELETE ON files "
        "FOR EACH ROW EXECUTE PROCEDURE guard_files()"
    ),
    ("asset_inspections", "trg_asset_inspections_guard"): (
        "CREATE TRIGGER trg_asset_inspections_guard BEFORE UPDATE OR DELETE ON asset_inspections "
        "FOR EACH ROW EXECUTE PROCEDURE guard_asset_inspections()"
    ),
}


def _exists(bind, sql: str, **params) -> bool:
    return bind.execute(sa.text(sql), params).first() is not None


def _table(bind, name: str) -> bool:
    return _exists(
        bind,
        "SELECT 1 FROM information_schema.tables WHERE table_schema = 'public' AND table_name = :n",
        n=name,
    )


def upgrade() -> None:
    bind = op.get_bind()
    for name in ("assets", "employees"):
        if not _table(bind, name):
            raise RuntimeError(f"Cannot apply f3c9a5e7b2d4: table {name} is missing. The revision was not changed.")
    for name, ddl in TABLES.items():
        if _table(bind, name):
            raise RuntimeError(
                f"Cannot apply f3c9a5e7b2d4: table {name} already exists. "
                "Check it was not created by hand. The revision was not changed."
            )
        op.execute(sa.text(ddl))
    for name, ddl in INDEXES.items():
        if not _exists(bind, "SELECT 1 FROM pg_indexes WHERE schemaname='public' AND indexname=:n", n=name):
            op.execute(sa.text(ddl))
    for ddl in FUNCTIONS:
        op.execute(sa.text(ddl))
    for (_table_name, _trigger), ddl in TRIGGERS.items():
        op.execute(sa.text(ddl))


def downgrade() -> None:
    bind = op.get_bind()
    used = [
        name
        for name in TABLES
        if _table(bind, name) and bind.execute(sa.text(f"SELECT COUNT(*) FROM {name}")).scalar()
    ]
    if used:
        raise RuntimeError(
            "Refusing to downgrade f3c9a5e7b2d4: "
            + ", ".join(used)
            + " hold data (photos, inspections or settings). Dropping them would delete it."
        )
    for name in ("asset_inspections", "files", "app_settings"):
        if _table(bind, name):
            op.execute(sa.text(f"DROP TABLE {name}"))
    op.execute(sa.text("DROP FUNCTION IF EXISTS guard_files()"))
    op.execute(sa.text("DROP FUNCTION IF EXISTS guard_asset_inspections()"))
