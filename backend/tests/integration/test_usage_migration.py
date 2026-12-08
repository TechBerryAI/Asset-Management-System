"""Revision f7a3c1e9b5d2 (monthly usage entries) against a disposable local database."""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError

from tests.integration import migration_support as ms

PARENT = "e6b8c0d2f4a7"
REVISION = "f7a3c1e9b5d2"
TABLE = "software_usage_entries"


@pytest.fixture(scope="module")
def engine():
    engine = ms.create_database()
    yield engine
    ms.drop_database(engine)


@pytest.fixture(autouse=True)
def parent_database(engine: Engine):
    ms.reset_to_parent(engine, PARENT, drop_tables=[TABLE])
    with engine.begin() as conn:
        product = conn.execute(
            text("INSERT INTO software_products (name, category) VALUES ('OpenAI API', 'AI') RETURNING id")
        ).scalar()
        conn.execute(
            text(
                "INSERT INTO software_subscriptions (product_id, plan_name, license_model, billing_cycle, "
                "currency, start_date) VALUES (:p, 'Pay as you go', 'USAGE', 'USAGE', 'USD', CURRENT_DATE)"
            ),
            {"p": product},
        )
    yield


def _exists(engine: Engine) -> bool:
    with engine.connect() as conn:
        return conn.execute(text("SELECT to_regclass('public.software_usage_entries')")).scalar() is not None


def _subscription(engine: Engine) -> int:
    with engine.connect() as conn:
        return conn.execute(text("SELECT id FROM software_subscriptions")).scalar()


def _insert(conn, subscription_id: int, period: str, amount: str = "10") -> None:
    conn.execute(
        text(
            "INSERT INTO software_usage_entries (subscription_id, period, amount, currency) "
            "VALUES (:s, :p, :a, 'USD')"
        ),
        {"s": subscription_id, "p": period, "a": amount},
    )


@pytest.mark.integration
def test_upgrade_adds_the_table_and_keeps_every_existing_row(engine: Engine):
    assert not _exists(engine)
    ms.assert_ok(ms.alembic("upgrade", REVISION))
    assert ms.version(engine) == [REVISION]
    assert _exists(engine)
    with engine.connect() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM software_subscriptions")).scalar() == 1
        assert conn.execute(text("SELECT COUNT(*) FROM software_usage_entries")).scalar() == 0


@pytest.mark.integration
def test_the_table_allows_one_non_negative_entry_per_plan_per_month(engine: Engine):
    ms.assert_ok(ms.alembic("upgrade", REVISION))
    sid = _subscription(engine)
    with engine.begin() as conn:
        _insert(conn, sid, "2026-11-01", "120.50")
    for period, amount in (("2026-11-01", "5"), ("2026-10-01", "-1"), ("2026-10-15", "5")):
        with pytest.raises(IntegrityError):
            with engine.begin() as conn:
                _insert(conn, sid, period, amount)
    with engine.connect() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM software_usage_entries")).scalar() == 1


@pytest.mark.integration
def test_entries_go_with_their_plan_but_never_with_anything_else(engine: Engine):
    ms.assert_ok(ms.alembic("upgrade", REVISION))
    sid = _subscription(engine)
    with engine.begin() as conn:
        _insert(conn, sid, "2026-11-01")
        conn.execute(text("DELETE FROM software_subscriptions WHERE id = :s"), {"s": sid})
    with engine.connect() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM software_usage_entries")).scalar() == 0
        assert conn.execute(text("SELECT COUNT(*) FROM software_products")).scalar() == 1


@pytest.mark.integration
def test_downgrade_removes_only_the_new_table_when_it_is_empty(engine: Engine):
    ms.assert_ok(ms.alembic("upgrade", REVISION))
    ms.assert_ok(ms.alembic("downgrade", PARENT))
    assert ms.version(engine) == [PARENT]
    assert not _exists(engine)
    with engine.connect() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM software_subscriptions")).scalar() == 1
    ms.assert_ok(ms.alembic("upgrade", REVISION))
    assert _exists(engine)


@pytest.mark.integration
def test_downgrade_refuses_while_recorded_spend_would_be_lost(engine: Engine):
    ms.assert_ok(ms.alembic("upgrade", REVISION))
    with engine.begin() as conn:
        _insert(conn, _subscription(engine), "2026-11-01", "99")
    refused = ms.alembic("downgrade", PARENT)
    assert refused.returncode != 0
    assert "Refusing to downgrade" in refused.stderr
    assert ms.version(engine) == [REVISION]
    with engine.connect() as conn:
        assert conn.execute(text("SELECT amount FROM software_usage_entries")).scalar() == 99
