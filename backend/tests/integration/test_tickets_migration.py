"""Revision c8f4a2e6b9d3 (asset tickets, integration events) on a disposable local database."""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import DBAPIError

from tests.integration import migration_support as ms

PARENT = "b6e2d8f4a7c1"
REVISION = "c8f4a2e6b9d3"
TABLES = ("integration_events", "asset_ticket_comments", "asset_tickets")


@pytest.fixture(scope="module")
def engine():
    engine = ms.create_database()
    yield engine
    ms.drop_database(engine)


@pytest.fixture(autouse=True)
def parent_database(engine: Engine):
    ms.reset_to_parent(engine, PARENT, drop_tables=TABLES)
    yield


@pytest.mark.integration
def test_upgrade_creates_the_tables(engine: Engine):
    ms.assert_ok(ms.alembic("upgrade", REVISION))
    assert ms.version(engine) == [REVISION]
    with engine.connect() as conn:
        for table in TABLES:
            assert conn.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar() == 0


@pytest.mark.integration
def test_one_ticket_per_external_reference_and_one_row_per_inbound_event(engine: Engine):
    ms.assert_ok(ms.alembic("upgrade", REVISION))
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO asset_tickets (title, external_system, external_ticket_id) VALUES ('a', 'TASQBERRY', 'T1')"))
        conn.execute(text("INSERT INTO integration_events (system, direction, event_type, event_id, status) VALUES ('TASQBERRY', 'IN', 'ticket.created', 'e1', 'PROCESSED')"))
        # Outbound rows may share ids with nothing; the uniqueness is for inbound events only.
        conn.execute(text("INSERT INTO integration_events (system, direction, event_type, event_id, status) VALUES ('TASQBERRY', 'OUT', 'x', 'e1', 'HELD')"))
    for sql in (
        "INSERT INTO asset_tickets (title, external_system, external_ticket_id) VALUES ('b', 'TASQBERRY', 'T1')",
        "INSERT INTO integration_events (system, direction, event_type, event_id, status) VALUES ('TASQBERRY', 'IN', 'ticket.created', 'e1', 'RECEIVED')",
    ):
        with pytest.raises(DBAPIError):
            with engine.begin() as conn:
                conn.execute(text(sql))


@pytest.mark.integration
def test_downgrade_refuses_while_tickets_exist(engine: Engine):
    ms.assert_ok(ms.alembic("upgrade", REVISION))
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO asset_tickets (title) VALUES ('Keyboard broken')"))
    refused = ms.alembic("downgrade", PARENT)
    assert refused.returncode != 0
    assert "Refusing to downgrade c8f4a2e6b9d3" in refused.stderr
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM asset_tickets"))
    ms.assert_ok(ms.alembic("downgrade", PARENT))
