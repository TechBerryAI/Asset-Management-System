"""Revision d4f6a8c0e2b5 (company holidays) on a disposable local database."""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import DBAPIError

from tests.integration import migration_support as ms

PARENT = "c3e5a7b9d1f4"
REVISION = "d4f6a8c0e2b5"


@pytest.fixture(scope="module")
def engine():
    engine = ms.create_database()
    yield engine
    ms.drop_database(engine)


@pytest.fixture(autouse=True)
def parent_database(engine: Engine):
    ms.reset_to_parent(engine, PARENT, drop_tables=("company_holidays",))
    yield


@pytest.mark.integration
def test_upgrade_adds_one_empty_table_and_changes_nothing_else(engine: Engine):
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO users (email, full_name, hashed_password, role) VALUES ('a@company.com', 'A', 'x', 'User')"))
        before = conn.execute(text("SELECT COUNT(*) FROM approval_requests")).scalar()
    ms.assert_ok(ms.alembic("upgrade", REVISION))
    assert ms.version(engine) == [REVISION]
    with engine.connect() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM company_holidays")).scalar() == 0
        assert conn.execute(text("SELECT COUNT(*) FROM users")).scalar() == 1
        assert conn.execute(text("SELECT COUNT(*) FROM approval_requests")).scalar() == before


@pytest.mark.integration
def test_a_date_can_be_a_holiday_only_once_and_needs_a_name(engine: Engine):
    ms.assert_ok(ms.alembic("upgrade", REVISION))
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO company_holidays (holiday_date, name) VALUES ('2026-12-25', 'Year-end')"))
        created = conn.execute(text("SELECT created_at FROM company_holidays")).scalar()
    assert created is not None  # filled in by the database
    for sql in (
        "INSERT INTO company_holidays (holiday_date, name) VALUES ('2026-12-25', 'Again')",
        "INSERT INTO company_holidays (holiday_date, name) VALUES ('2026-12-26', NULL)",
        "INSERT INTO company_holidays (holiday_date, name) VALUES (NULL, 'No date')",
    ):
        with pytest.raises(DBAPIError):
            with engine.begin() as conn:
                conn.execute(text(sql))


@pytest.mark.integration
def test_downgrade_drops_only_the_holiday_table_and_upgrade_can_repeat(engine: Engine):
    ms.assert_ok(ms.alembic("upgrade", REVISION))
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO company_holidays (holiday_date, name) VALUES ('2026-12-25', 'Year-end')"))
    ms.assert_ok(ms.alembic("downgrade", PARENT))
    assert ms.version(engine) == [PARENT]
    with engine.connect() as conn:
        assert conn.execute(text("SELECT to_regclass('company_holidays')")).scalar() is None
        assert conn.execute(text("SELECT to_regclass('approval_quotations')")).scalar() is not None  # the parent's tables stay
    ms.assert_ok(ms.alembic("upgrade", REVISION))
    assert ms.version(engine) == [REVISION]
