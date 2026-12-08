"""Revision b6e2d8f4a7c1 (approval workflow) on a disposable local database."""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import DBAPIError

from tests.integration import migration_support as ms

PARENT = "a5d1c7e9f3b6"
REVISION = "b6e2d8f4a7c1"
TABLES = ("approval_steps", "approval_requests", "approval_rules")


@pytest.fixture(scope="module")
def engine():
    engine = ms.create_database()
    yield engine
    ms.drop_database(engine)


@pytest.fixture(autouse=True)
def parent_database(engine: Engine):
    ms.reset_to_parent(engine, PARENT, drop_tables=TABLES)
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO users (email, full_name, hashed_password, role) "
                "VALUES ('req@company.com', 'Requester', 'x', 'User')"
            )
        )
    yield


def _user_id(engine: Engine) -> int:
    with engine.connect() as conn:
        return conn.execute(text("SELECT id FROM users WHERE email = 'req@company.com'")).scalar()


@pytest.mark.integration
def test_upgrade_creates_empty_tables_and_leaves_users_alone(engine: Engine):
    ms.assert_ok(ms.alembic("upgrade", REVISION))
    assert ms.version(engine) == [REVISION]
    with engine.connect() as conn:
        for table in TABLES:
            assert conn.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar() == 0
        assert conn.execute(text("SELECT COUNT(*) FROM users")).scalar() == 1


@pytest.mark.integration
def test_constraints_hold_after_upgrade(engine: Engine):
    ms.assert_ok(ms.alembic("upgrade", REVISION))
    uid = _user_id(engine)
    with engine.begin() as conn:
        req = conn.execute(
            text(
                "INSERT INTO approval_requests (request_type, title, requested_by_user_id, requested_by_name, "
                "requested_by_email) VALUES ('DISPOSAL', 'Old laptop', :u, 'Requester', 'req@company.com') RETURNING id"
            ),
            {"u": uid},
        ).scalar()
        conn.execute(
            text("INSERT INTO approval_steps (request_id, step_no, label) VALUES (:r, 1, 'IT Head')"), {"r": req}
        )
    for sql in (
        "INSERT INTO approval_steps (request_id, step_no, label) SELECT id, 1, 'Again' FROM approval_requests",
        "UPDATE approval_requests SET status = 'MAYBE'",
        "INSERT INTO approval_rules (request_type, name, steps, min_amount, max_amount) VALUES ('PROCUREMENT', 'x', '[]', 10, 5)",
    ):
        with pytest.raises(DBAPIError):
            with engine.begin() as conn:
                conn.execute(text(sql))
    # Deleting the requester's account keeps the request and its copied name.
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM users WHERE id = :u"), {"u": uid})
        row = conn.execute(text("SELECT requested_by_user_id, requested_by_name FROM approval_requests")).one()
    assert (row.requested_by_user_id, row.requested_by_name) == (None, "Requester")


@pytest.mark.integration
def test_downgrade_refuses_while_requests_exist(engine: Engine):
    ms.assert_ok(ms.alembic("upgrade", REVISION))
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO approval_requests (request_type, title, requested_by_name, requested_by_email) "
                "VALUES ('OTHER', 'x', 'R', 'r@company.com')"
            )
        )
    refused = ms.alembic("downgrade", PARENT)
    assert refused.returncode != 0
    assert "Refusing to downgrade b6e2d8f4a7c1" in refused.stderr
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM approval_requests"))
    ms.assert_ok(ms.alembic("downgrade", PARENT))
    assert ms.version(engine) == [PARENT]
