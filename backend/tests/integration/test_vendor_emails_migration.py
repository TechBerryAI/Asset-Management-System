"""Revision a5d1c7e9f3b6 (vendor email fields, templates, outbox) on a disposable local database."""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.engine import Engine

from tests.integration import migration_support as ms

PARENT = "f3c9a5e7b2d4"
REVISION = "a5d1c7e9f3b6"
VENDOR_COLUMNS = ("repair_email", "sales_email", "cc_emails", "expected_reply_days")


@pytest.fixture(scope="module")
def engine():
    engine = ms.create_database()
    yield engine
    ms.drop_database(engine)


@pytest.fixture(autouse=True)
def parent_database(engine: Engine):
    ms.reset_to_parent(
        engine,
        PARENT,
        drop_tables=["email_outbox", "email_templates"],
        drop_columns=[("vendors", c) for c in VENDOR_COLUMNS],
    )
    with engine.begin() as conn:
        conn.execute(
            text("INSERT INTO vendors (vendor_code, name, email) VALUES ('VEN-M', 'Mig Vendor', 'v@example.com')")
        )
    yield


@pytest.mark.integration
def test_upgrade_adds_columns_and_tables_without_touching_vendors(engine: Engine):
    ms.assert_ok(ms.alembic("upgrade", REVISION))
    assert ms.version(engine) == [REVISION]
    with engine.connect() as conn:
        vendor = conn.execute(text("SELECT name, email, repair_email FROM vendors")).one()
        assert (vendor.name, vendor.email, vendor.repair_email) == ("Mig Vendor", "v@example.com", None)
        assert conn.execute(text("SELECT COUNT(*) FROM email_outbox")).scalar() == 0


@pytest.mark.integration
def test_downgrade_refuses_while_emails_exist(engine: Engine):
    ms.assert_ok(ms.alembic("upgrade", REVISION))
    with engine.begin() as conn:
        conn.execute(
            text("INSERT INTO email_outbox (to_addrs, subject, body) VALUES ('v@example.com', 'Hi', 'Body')")
        )
    refused = ms.alembic("downgrade", PARENT)
    assert refused.returncode != 0
    assert "Refusing to downgrade a5d1c7e9f3b6" in refused.stderr
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM email_outbox"))
    ms.assert_ok(ms.alembic("downgrade", PARENT))
    assert ms.version(engine) == [PARENT]
