"""Revision d1a7e3c5b9f2 (audit_log) against a disposable local database."""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import DBAPIError

from tests.integration import migration_support as ms

PARENT = "c7e4a9b2f1d8"
REVISION = "d1a7e3c5b9f2"


@pytest.fixture(scope="module")
def engine():
    engine = ms.create_database()
    yield engine
    ms.drop_database(engine)


@pytest.fixture(autouse=True)
def parent_database(engine: Engine):
    ms.reset_to_parent(
        engine, PARENT, drop_tables=["audit_log"], drop_functions=["prevent_audit_log_mutation"]
    )
    with engine.begin() as conn:
        type_id = conn.execute(text("SELECT id FROM asset_types WHERE code = 'LAPTOP'")).scalar()
        conn.execute(
            text(
                "INSERT INTO users (email, full_name, hashed_password, role) "
                "VALUES ('it@company.com', 'IT Admin', 'x', 'Admin')"
            )
        )
        asset_id = conn.execute(
            text(
                "INSERT INTO assets (asset_code, asset_type_id, brand, model, serial_number) "
                "VALUES ('AST-AUD-1', :t, 'Dell', 'Latitude', 'SN-AUD-1') RETURNING id"
            ),
            {"t": type_id},
        ).scalar()
        conn.execute(
            text(
                "INSERT INTO asset_history (asset_id, action, description, performed_by, actor_email, metadata) "
                "VALUES (:a, 'ADDED_TO_INVENTORY', 'Added', 'IT Admin', 'it@company.com', NULL), "
                "(:a, 'LOST', 'Marked lost', 'IT Admin', 'it@company.com', '{\"reason\": \"Taxi\"}')"
            ),
            {"a": asset_id},
        )
    yield


def _count(engine: Engine, sql: str) -> int:
    with engine.connect() as conn:
        return int(conn.execute(text(sql)).scalar() or 0)


@pytest.mark.integration
def test_upgrade_creates_the_table_and_copies_the_old_timeline_once(engine: Engine):
    ms.assert_ok(ms.alembic("upgrade", REVISION))
    assert ms.version(engine) == [REVISION]
    assert _count(engine, "SELECT COUNT(*) FROM audit_log WHERE source = 'legacy'") == 2
    with engine.connect() as conn:
        lost = conn.execute(
            text("SELECT reason, actor_user_id, asset_id FROM audit_log WHERE action = 'LOST'")
        ).one()
    assert lost.reason == "Taxi"
    assert lost.actor_user_id is not None
    assert lost.asset_id is not None
    # Asset history is untouched.
    assert _count(engine, "SELECT COUNT(*) FROM asset_history") == 2

    # Running the copy again (downgrade is refused only for new rows) never doubles it.
    ms.assert_ok(ms.alembic("downgrade", PARENT))
    ms.assert_ok(ms.alembic("upgrade", REVISION))
    assert _count(engine, "SELECT COUNT(*) FROM audit_log") == 2


@pytest.mark.integration
def test_rows_are_append_only_after_upgrade(engine: Engine):
    ms.assert_ok(ms.alembic("upgrade", REVISION))
    with pytest.raises(DBAPIError, match="append-only"):
        with engine.begin() as conn:
            conn.execute(text("UPDATE audit_log SET summary = 'changed'"))
    with pytest.raises(DBAPIError, match="append-only"):
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM audit_log"))


@pytest.mark.integration
def test_downgrade_refuses_while_new_audit_records_exist(engine: Engine):
    ms.assert_ok(ms.alembic("upgrade", REVISION))
    with engine.begin() as conn:
        conn.execute(
            text("INSERT INTO audit_log (entity_type, action, source) VALUES ('asset', 'UPDATED', 'web')")
        )
    refused = ms.alembic("downgrade", PARENT)
    assert refused.returncode != 0
    assert "Refusing to downgrade d1a7e3c5b9f2" in refused.stderr
    assert ms.version(engine) == [REVISION]


@pytest.mark.integration
def test_upgrade_stops_on_a_mismatched_existing_table(engine: Engine):
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE audit_log (id SERIAL PRIMARY KEY, action VARCHAR(10))"))
    failed = ms.alembic("upgrade", REVISION)
    assert failed.returncode != 0
    assert "Cannot apply d1a7e3c5b9f2" in failed.stderr
    assert ms.version(engine) == [PARENT]
