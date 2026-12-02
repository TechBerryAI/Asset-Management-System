"""Revision e2b8f4d6a1c3 (AI spend subscription fields) against a disposable local database."""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.engine import Engine

from tests.integration import migration_support as ms

PARENT = "d1a7e3c5b9f2"
REVISION = "e2b8f4d6a1c3"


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
        drop_columns=[
            ("software_subscriptions", "cost_owner_department"),
            ("software_subscriptions", "onboarded_on"),
        ],
    )
    with engine.begin() as conn:
        product = conn.execute(
            text("INSERT INTO software_products (name, category) VALUES ('ChatGPT', 'AI') RETURNING id")
        ).scalar()
        conn.execute(
            text(
                "INSERT INTO software_subscriptions (product_id, plan_name, license_model, billing_cycle, "
                "period_cost, start_date) VALUES (:p, 'Team', 'ORGANIZATION', 'MONTHLY', 100, CURRENT_DATE)"
            ),
            {"p": product},
        )
    yield


def _columns(engine: Engine) -> set[str]:
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema='public' AND table_name='software_subscriptions'"
            )
        )
        return {r[0] for r in rows}


@pytest.mark.integration
def test_upgrade_adds_empty_columns_and_keeps_existing_rows(engine: Engine):
    ms.assert_ok(ms.alembic("upgrade", REVISION))
    assert ms.version(engine) == [REVISION]
    assert {"cost_owner_department", "onboarded_on"} <= _columns(engine)
    with engine.connect() as conn:
        row = conn.execute(
            text("SELECT plan_name, period_cost, cost_owner_department FROM software_subscriptions")
        ).one()
    assert row.plan_name == "Team"
    assert row.period_cost == 100
    assert row.cost_owner_department is None


@pytest.mark.integration
def test_downgrade_refuses_while_the_new_columns_hold_data(engine: Engine):
    ms.assert_ok(ms.alembic("upgrade", REVISION))
    with engine.begin() as conn:
        conn.execute(text("UPDATE software_subscriptions SET cost_owner_department = 'Marketing'"))
    refused = ms.alembic("downgrade", PARENT)
    assert refused.returncode != 0
    assert "Refusing to downgrade e2b8f4d6a1c3" in refused.stderr
    with engine.begin() as conn:
        conn.execute(text("UPDATE software_subscriptions SET cost_owner_department = NULL"))
    ms.assert_ok(ms.alembic("downgrade", PARENT))
    assert "cost_owner_department" not in _columns(engine)
