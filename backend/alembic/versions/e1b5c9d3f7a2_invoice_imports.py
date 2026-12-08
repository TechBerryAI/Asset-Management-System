"""invoice PDF imports and their units

Revision ID: e1b5c9d3f7a2
Revises: c8f4a2e6b9d3
Create Date: 2026-11-26 14:00:00.000000

Additive only: two new tables. No existing table or row is changed. Downgrade
refuses while either table holds a row.
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "e1b5c9d3f7a2"
down_revision: Union[str, None] = "c8f4a2e6b9d3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLES = {
    "invoice_imports": """
CREATE TABLE invoice_imports (
    id                 SERIAL PRIMARY KEY,
    organization_id    INTEGER       NULL,
    reference_no       VARCHAR(40)   NULL,
    file_id            INTEGER       NOT NULL REFERENCES files (id),
    file_checksum      VARCHAR(64)   NOT NULL,
    status             VARCHAR(30)   NOT NULL,
    vendor_id          INTEGER       NULL REFERENCES vendors (id),
    vendor_name        VARCHAR(255)  NULL,
    vendor_gstin       VARCHAR(20)   NULL,
    invoice_no         VARCHAR(60)   NULL,
    invoice_date       DATE          NULL,
    po_number          VARCHAR(60)   NULL,
    subtotal           NUMERIC(14,2) NULL,
    tax_total          NUMERIC(14,2) NULL,
    grand_total        NUMERIC(14,2) NULL,
    currency           VARCHAR(3)    NOT NULL DEFAULT 'INR',
    extraction_method  VARCHAR(20)   NOT NULL DEFAULT 'none',
    raw_text           TEXT          NULL,
    extracted          JSONB         NULL,
    confidence         JSONB         NULL,
    issues             JSONB         NULL,
    uploaded_by        VARCHAR(255)  NULL,
    uploaded_by_email  VARCHAR(255)  NULL,
    reviewed_by        VARCHAR(255)  NULL,
    approved_by        VARCHAR(255)  NULL,
    approved_at        TIMESTAMPTZ   NULL,
    rejected_reason    TEXT          NULL,
    error              TEXT          NULL,
    created_at         TIMESTAMPTZ   NOT NULL DEFAULT NOW(),
    updated_at         TIMESTAMPTZ   NOT NULL DEFAULT NOW(),

    CONSTRAINT uq_invoice_imports_reference_no UNIQUE (reference_no),
    CONSTRAINT ck_invoice_imports_status CHECK (
        status IN ('READY_FOR_REVIEW', 'NEEDS_MANUAL', 'DUPLICATE', 'REJECTED', 'ASSETS_CREATED')
    )
)""",
    "invoice_import_items": """
CREATE TABLE invoice_import_items (
    id               SERIAL PRIMARY KEY,
    import_id        INTEGER       NOT NULL REFERENCES invoice_imports (id),
    line_no          INTEGER       NOT NULL,
    description      VARCHAR(500)  NULL,
    asset_type_id    INTEGER       NULL REFERENCES asset_types (id),
    brand            VARCHAR(100)  NULL,
    model            VARCHAR(100)  NULL,
    serial_number    VARCHAR(100)  NULL,
    unit_price       NUMERIC(12,2) NULL,
    tax_amount       NUMERIC(12,2) NULL,
    warranty_months  INTEGER       NULL,
    processor        VARCHAR(100)  NULL,
    ram              VARCHAR(50)   NULL,
    storage          VARCHAR(50)   NULL,
    confidence       JSONB         NULL,
    asset_id         INTEGER       NULL REFERENCES assets (id),
    created_at       TIMESTAMPTZ   NOT NULL DEFAULT NOW()
)""",
}

INDEXES = {
    "ix_invoice_imports_organization_id": "CREATE INDEX ix_invoice_imports_organization_id ON invoice_imports (organization_id)",
    "ix_invoice_imports_file_checksum": "CREATE INDEX ix_invoice_imports_file_checksum ON invoice_imports (file_checksum)",
    "ix_invoice_imports_status": "CREATE INDEX ix_invoice_imports_status ON invoice_imports (status)",
    "ix_invoice_imports_vendor_invoice": "CREATE INDEX ix_invoice_imports_vendor_invoice ON invoice_imports (vendor_id, invoice_no)",
    "ix_invoice_import_items_import_id": "CREATE INDEX ix_invoice_import_items_import_id ON invoice_import_items (import_id)",
    # An invoice can be turned into assets only once per vendor.
    "uq_invoice_imports_applied": (
        "CREATE UNIQUE INDEX uq_invoice_imports_applied ON invoice_imports (vendor_id, lower(invoice_no)) "
        "WHERE status = 'ASSETS_CREATED'"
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
    for name in ("files", "vendors", "asset_types", "assets"):
        if not _table(bind, name):
            raise RuntimeError(f"Cannot apply e1b5c9d3f7a2: table {name} is missing. The revision was not changed.")
    for name, ddl in TABLES.items():
        if _table(bind, name):
            raise RuntimeError(f"Cannot apply e1b5c9d3f7a2: table {name} already exists. The revision was not changed.")
        op.execute(sa.text(ddl))
    for ddl in INDEXES.values():
        op.execute(sa.text(ddl))


def downgrade() -> None:
    bind = op.get_bind()
    used = [n for n in TABLES if _table(bind, n) and bind.execute(sa.text(f"SELECT COUNT(*) FROM {n}")).scalar()]
    if used:
        raise RuntimeError("Refusing to downgrade e1b5c9d3f7a2: " + ", ".join(used) + " hold invoice data.")
    for name in ("invoice_import_items", "invoice_imports"):
        if _table(bind, name):
            op.execute(sa.text(f"DROP TABLE {name}"))
