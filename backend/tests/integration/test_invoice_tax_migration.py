"""Revision a9d4b7e1c3f5 (invoice import: due date, CGST, SGST, IGST) on a disposable local database."""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.engine import Engine

from tests.integration import migration_support as ms

PARENT = "f7a3c1e9b5d2"
REVISION = "a9d4b7e1c3f5"
COLUMNS = ("due_date", "cgst", "sgst", "igst")


def _columns(engine: Engine) -> dict[str, tuple[str, str]]:
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT column_name, data_type, is_nullable FROM information_schema.columns "
                "WHERE table_name = 'invoice_imports' AND column_name = ANY(:names)"
            ),
            {"names": list(COLUMNS)},
        ).all()
    return {name: (kind, nullable) for name, kind, nullable in rows}


@pytest.fixture(scope="module")
def engine():
    engine = ms.create_database()
    yield engine
    ms.drop_database(engine)


@pytest.fixture(autouse=True)
def parent_database(engine: Engine):
    ms.reset_to_parent(engine, PARENT, drop_columns=[("invoice_imports", c) for c in COLUMNS])
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO vendors (vendor_code, name) VALUES ('VEN-T', 'Tax Vendor')"))
        conn.execute(
            text(
                "INSERT INTO files (entity_type, file_name, content_type, size_bytes, checksum_sha256, storage_key, file_data) "
                "VALUES ('invoice_import', 'a.pdf', 'application/pdf', 4, 'abc', 'db:tax', '\x25504446')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO invoice_imports (file_id, file_checksum, status, invoice_no, grand_total) "
                "SELECT id, 'abc', 'NEEDS_MANUAL', 'OLD-1', 1180.00 FROM files LIMIT 1"
            )
        )
    yield


@pytest.mark.integration
def test_upgrade_adds_four_empty_nullable_columns_and_keeps_the_existing_import(engine: Engine):
    assert _columns(engine) == {}
    ms.assert_ok(ms.alembic("upgrade", REVISION))
    assert ms.version(engine) == [REVISION]
    assert _columns(engine) == {
        "due_date": ("date", "YES"),
        "cgst": ("numeric", "YES"),
        "sgst": ("numeric", "YES"),
        "igst": ("numeric", "YES"),
    }
    with engine.connect() as conn:
        row = conn.execute(text("SELECT invoice_no, grand_total, due_date, cgst, sgst, igst FROM invoice_imports")).one()
    assert row == ("OLD-1", 1180, None, None, None, None)


@pytest.mark.integration
def test_the_new_columns_hold_amounts_to_the_paisa(engine: Engine):
    ms.assert_ok(ms.alembic("upgrade", REVISION))
    with engine.begin() as conn:
        conn.execute(text("UPDATE invoice_imports SET due_date = '2026-11-27', cgst = 9000.50, sgst = 9000.50, igst = 12345678901.25"))
        row = conn.execute(text("SELECT due_date::text, cgst::text, sgst::text, igst::text FROM invoice_imports")).one()
    assert row == ("2026-11-27", "9000.50", "9000.50", "12345678901.25")


@pytest.mark.integration
def test_upgrade_can_be_applied_again_and_on_a_database_built_from_schema_sql(engine: Engine):
    ms.assert_ok(ms.alembic("upgrade", REVISION))
    ms.reset_to_parent(engine, PARENT)  # schema.sql as it is: the columns are already there
    assert set(_columns(engine)) == set(COLUMNS)
    ms.assert_ok(ms.alembic("upgrade", REVISION))
    assert ms.version(engine) == [REVISION]
    assert set(_columns(engine)) == set(COLUMNS)


@pytest.mark.integration
def test_downgrade_removes_only_the_new_columns_when_nothing_was_stored_in_them(engine: Engine):
    ms.assert_ok(ms.alembic("upgrade", REVISION))
    ms.assert_ok(ms.alembic("downgrade", PARENT))
    assert ms.version(engine) == [PARENT]
    assert _columns(engine) == {}
    with engine.connect() as conn:
        assert conn.execute(text("SELECT invoice_no FROM invoice_imports")).scalar() == "OLD-1"


@pytest.mark.integration
def test_downgrade_refuses_while_a_reviewer_value_would_be_lost(engine: Engine):
    ms.assert_ok(ms.alembic("upgrade", REVISION))
    with engine.begin() as conn:
        conn.execute(text("UPDATE invoice_imports SET igst = 180.00"))
    refused = ms.alembic("downgrade", PARENT)
    assert refused.returncode != 0
    assert "Refusing to downgrade a9d4b7e1c3f5" in refused.stderr
    assert ms.version(engine) == [REVISION]
    assert set(_columns(engine)) == set(COLUMNS)
    with engine.begin() as conn:
        conn.execute(text("UPDATE invoice_imports SET igst = NULL"))
    ms.assert_ok(ms.alembic("downgrade", PARENT))
    assert _columns(engine) == {}
