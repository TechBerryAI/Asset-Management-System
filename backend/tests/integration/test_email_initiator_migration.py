"""Revision e6b8c0d2f4a7 (who sent each email) on a disposable local database."""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.engine import Engine

from tests.integration import migration_support as ms

PARENT = "d4f6a8c0e2b5"
REVISION = "e6b8c0d2f4a7"
COLUMNS = (("email_outbox", "created_by_user_id"), ("email_outbox", "failure_alerted_at"))


@pytest.fixture(scope="module")
def engine():
    engine = ms.create_database()
    yield engine
    ms.drop_database(engine)


@pytest.fixture(autouse=True)
def parent_database(engine: Engine):
    ms.reset_to_parent(engine, PARENT, drop_columns=COLUMNS)
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO users (email, full_name, hashed_password, role) VALUES ('rahul@company.com', 'Rahul', 'x', 'User')"))
        for status, sender in (("SENT", "RAHUL@company.com"), ("FAILED", "rahul@company.com"), ("SENT", "gone@company.com"), ("QUEUED", None)):
            conn.execute(
                text("INSERT INTO email_outbox (to_addrs, subject, body, status, created_by_email) VALUES ('v@vendor.com', 's', 'b', :s, :e)"),
                {"s": status, "e": sender},
            )
    yield


@pytest.mark.integration
def test_upgrade_adds_the_sender_and_the_alert_guard_and_matches_old_emails_to_their_account(engine: Engine):
    ms.assert_ok(ms.alembic("upgrade", REVISION))
    assert ms.version(engine) == [REVISION]
    with engine.connect() as conn:
        rahul = conn.execute(text("SELECT id FROM users WHERE email = 'rahul@company.com'")).scalar()
        rows = conn.execute(text("SELECT status, created_by_email, created_by_user_id, failure_alerted_at FROM email_outbox ORDER BY id")).all()
    assert [r.created_by_user_id for r in rows] == [rahul, rahul, None, None]  # matched ignoring case; unknown senders stay empty
    # An email that had already failed is never alerted about afterwards; the others are untouched.
    assert [r.failure_alerted_at is not None for r in rows] == [False, True, False, False]


@pytest.mark.integration
def test_deleting_the_account_keeps_the_email_and_clears_the_sender(engine: Engine):
    ms.assert_ok(ms.alembic("upgrade", REVISION))
    with engine.begin() as conn:
        conn.execute(text("UPDATE email_outbox SET created_by_user_id = (SELECT id FROM users WHERE email = 'rahul@company.com') WHERE id = 1"))
        conn.execute(text("DELETE FROM users WHERE email = 'rahul@company.com'"))
        remaining = conn.execute(text("SELECT COUNT(*) FROM email_outbox")).scalar()
        sender = conn.execute(text("SELECT created_by_user_id FROM email_outbox WHERE id = 1")).scalar()
    assert remaining == 4 and sender is None


@pytest.mark.integration
def test_downgrade_removes_only_the_two_columns(engine: Engine):
    ms.assert_ok(ms.alembic("upgrade", REVISION))
    ms.assert_ok(ms.alembic("downgrade", PARENT))
    assert ms.version(engine) == [PARENT]
    with engine.connect() as conn:
        columns = {r[0] for r in conn.execute(text("SELECT column_name FROM information_schema.columns WHERE table_name = 'email_outbox'"))}
        assert not {"created_by_user_id", "failure_alerted_at"} & columns
        assert {"created_by", "created_by_email", "status"} <= columns
        assert conn.execute(text("SELECT COUNT(*) FROM email_outbox")).scalar() == 4
    ms.assert_ok(ms.alembic("upgrade", REVISION))
