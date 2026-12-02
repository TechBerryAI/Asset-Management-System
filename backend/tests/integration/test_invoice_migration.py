"""Revision e1b5c9d3f7a2 (invoice imports) on a disposable local database."""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import DBAPIError

from tests.integration import migration_support as ms

PARENT = "c8f4a2e6b9d3"
REVISION = "e1b5c9d3f7a2"
TABLES = ("invoice_import_items", "invoice_imports")


@pytest.fixture(scope="module")
def engine():
    engine = ms.create_database()
    yield engine
    ms.drop_database(engine)


@pytest.fixture(autouse=True)
def parent_database(engine: Engine):
    ms.reset_to_parent(engine, PARENT, drop_tables=TABLES)
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO vendors (vendor_code, name) VALUES ('VEN-I', 'Inv Vendor')"))
        conn.execute(
            text(
                "INSERT INTO files (entity_type, file_name, content_type, size_bytes, checksum_sha256, storage_key, file_data) "
                "VALUES ('invoice_import', 'a.pdf', 'application/pdf', 4, 'abc', 'db:inv', '\\x25504446')"
            )
        )
    yield


@pytest.mark.integration
def test_an_invoice_becomes_assets_only_once_per_vendor(engine: Engine):
    ms.assert_ok(ms.alembic("upgrade", REVISION))
    assert ms.version(engine) == [REVISION]
    insert = (
        "INSERT INTO invoice_imports (file_id, file_checksum, status, vendor_id, invoice_no) "
        "SELECT (SELECT id FROM files LIMIT 1), 'abc', :s, (SELECT id FROM vendors LIMIT 1), :n"
    )
    with engine.begin() as conn:
        conn.execute(text(insert), {"s": "ASSETS_CREATED", "n": "INV-1"})
        conn.execute(text(insert), {"s": "REJECTED", "n": "inv-1"})  # a rejected copy is fine
    with pytest.raises(DBAPIError):
        with engine.begin() as conn:
            conn.execute(text(insert), {"s": "ASSETS_CREATED", "n": "inv-1"})


@pytest.mark.integration
def test_downgrade_refuses_while_imports_exist(engine: Engine):
    ms.assert_ok(ms.alembic("upgrade", REVISION))
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO invoice_imports (file_id, file_checksum, status) "
                "SELECT id, 'abc', 'NEEDS_MANUAL' FROM files LIMIT 1"
            )
        )
    refused = ms.alembic("downgrade", PARENT)
    assert refused.returncode != 0
    assert "Refusing to downgrade e1b5c9d3f7a2" in refused.stderr
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM invoice_imports"))
    ms.assert_ok(ms.alembic("downgrade", PARENT))
