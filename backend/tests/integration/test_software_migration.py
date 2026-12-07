"""Software revision c7e4a9b2f1d8 against a disposable PostgreSQL database.

The baseline is the schema.sql snapshot with its software objects removed and the
database stamped at the parent revision b5d2e8f1a3c6. The application database is
never used.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL, Engine
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.core.config import get_settings
from app.schema_upgrade import sql_statements

BACKEND = Path(__file__).resolve().parents[2]
MIGRATION_DB = "asset_tracking_software_migration_test"
PARENT = "b5d2e8f1a3c6"
HEAD = "c7e4a9b2f1d8"

SOFTWARE_TABLES = {
    "software_products",
    "software_subscriptions",
    "software_allocations",
    "software_renewal_terms",
    "software_cost_changes",
    "software_history",
    "software_attachments",
}
SOFTWARE_FUNCTIONS = {
    "enforce_software_seat_cap",
    "prevent_software_cost_change_mutation",
    "prevent_software_history_mutation",
    "prevent_software_renewal_term_mutation",
}
SOFTWARE_TRIGGERS = {
    "trg_software_products_updated_at",
    "trg_software_subscriptions_updated_at",
    "trg_software_allocations_seat_cap",
    "trg_software_renewal_terms_no_update",
    "trg_software_renewal_terms_no_delete",
    "trg_software_cost_changes_no_update",
    "trg_software_cost_changes_no_delete",
    "trg_software_history_no_update",
    "trg_software_history_no_delete",
}


def _scrub(output: str) -> str:
    password = get_settings().db_password
    if password:
        output = output.replace(password, "***")
    return output


def _url(database: str) -> URL:
    settings = get_settings()
    return URL.create(
        "postgresql+psycopg2",
        username=settings.db_user,
        password=settings.db_password,
        host=settings.db_host,
        port=settings.db_port,
        database=database,
    )


def _admin_engine() -> Engine:
    if get_settings().db_name == MIGRATION_DB:
        raise RuntimeError("Refusing to use the application database for migration tests")
    return create_engine(_url("postgres"), pool_pre_ping=True, isolation_level="AUTOCOMMIT")


def _alembic(*args: str) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["DB_NAME"] = MIGRATION_DB
    completed = subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=BACKEND,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    completed.stdout = _scrub(completed.stdout)
    completed.stderr = _scrub(completed.stderr)
    return completed


@pytest.fixture(scope="module")
def migration_engine():
    admin = _admin_engine()
    with admin.connect() as conn:
        conn.execute(text(f"DROP DATABASE IF EXISTS {MIGRATION_DB} WITH (FORCE)"))
        conn.execute(text(f"CREATE DATABASE {MIGRATION_DB}"))
    admin.dispose()
    engine = create_engine(_url(MIGRATION_DB), pool_pre_ping=True)
    yield engine
    engine.dispose()
    admin = _admin_engine()
    with admin.connect() as conn:
        conn.execute(text(f"DROP DATABASE IF EXISTS {MIGRATION_DB} WITH (FORCE)"))
    admin.dispose()


@pytest.fixture(autouse=True)
def parent_database(migration_engine: Engine):
    """schema.sql without software objects, stamped at the parent revision, with hardware rows."""
    with migration_engine.connect() as conn:
        if conn.execute(text("SELECT current_database()")).scalar() != MIGRATION_DB:
            raise RuntimeError("Refusing to reset a database that is not the migration test database")
    script = (BACKEND / "schema.sql").read_text(encoding="utf-8")
    with migration_engine.begin() as conn:
        conn.execute(text("DROP SCHEMA IF EXISTS public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
        for statement in sql_statements(script):
            conn.exec_driver_sql(statement)
        # schema.sql also holds a later revision's table (f7a3c1e9b5d2); it is not part of this baseline.
        conn.execute(text("DROP TABLE IF EXISTS software_usage_entries CASCADE"))
        for table in sorted(SOFTWARE_TABLES):
            conn.execute(text(f"DROP TABLE IF EXISTS {table} CASCADE"))
        for function in sorted(SOFTWARE_FUNCTIONS):
            conn.execute(text(f"DROP FUNCTION IF EXISTS {function}() CASCADE"))
        conn.execute(
            text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL PRIMARY KEY)")
        )
        conn.execute(text("INSERT INTO alembic_version (version_num) VALUES (:v)"), {"v": PARENT})
        _seed_hardware(conn)
    yield


def _seed_hardware(conn) -> None:
    conn.execute(
        text(
            """
            INSERT INTO vendors (vendor_code, name) VALUES ('VEN-MIG', 'Migration Vendor');
            """
        )
    )
    conn.execute(
        text(
            """
            INSERT INTO employees (employee_code, name, email, department, designation, location)
            VALUES ('EMP-MIG', 'Mig Person', 'mig@company.com', 'Engineering', 'Dev', 'Mumbai');
            """
        )
    )
    type_id = conn.execute(text("SELECT id FROM asset_types WHERE code = 'LAPTOP'")).scalar()
    conn.execute(
        text(
            """
            INSERT INTO assets (asset_code, asset_type_id, brand, model, serial_number, vendor_id)
            VALUES ('AST-MIG-1', :type_id, 'Dell', 'Latitude', 'SN-MIG-1',
                    (SELECT id FROM vendors WHERE vendor_code = 'VEN-MIG'))
            """
        ),
        {"type_id": type_id},
    )


# ------------------------------------------------------------------------- snapshots


def _hardware_tables(conn) -> list[str]:
    return list(
        conn.execute(
            text(
                r"""
                SELECT table_name FROM information_schema.tables
                WHERE table_schema = 'public' AND table_type = 'BASE TABLE'
                  AND table_name NOT LIKE 'software\_%'
                  AND table_name <> 'alembic_version'
                ORDER BY table_name
                """
            )
        ).scalars()
    )


def _hardware_snapshot(engine: Engine) -> dict:
    with engine.connect() as conn:
        tables = _hardware_tables(conn)
        columns = conn.execute(
            text(
                r"""
                SELECT table_name, column_name, data_type, is_nullable, column_default,
                       character_maximum_length, numeric_precision, numeric_scale
                FROM information_schema.columns
                WHERE table_schema = 'public'
                  AND table_name NOT LIKE 'software\_%'
                  AND table_name <> 'alembic_version'
                ORDER BY table_name, ordinal_position
                """
            )
        ).all()
        indexes = conn.execute(
            text(
                r"""
                SELECT indexname, indexdef FROM pg_indexes
                WHERE schemaname = 'public' AND tablename NOT LIKE 'software\_%'
                  AND tablename <> 'alembic_version'
                ORDER BY indexname
                """
            )
        ).all()
        constraints = conn.execute(
            text(
                r"""
                SELECT conrelid::regclass::text AS tbl, conname, pg_get_constraintdef(oid) AS def
                FROM pg_constraint
                WHERE connamespace = 'public'::regnamespace
                  AND conrelid::regclass::text NOT LIKE 'software\_%'
                  AND conrelid::regclass::text <> 'alembic_version'
                ORDER BY tbl, conname
                """
            )
        ).all()
        triggers = conn.execute(
            text(
                r"""
                SELECT c.relname, t.tgname FROM pg_trigger t
                JOIN pg_class c ON c.oid = t.tgrelid
                JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE n.nspname = 'public' AND NOT t.tgisinternal
                  AND c.relname NOT LIKE 'software\_%'
                ORDER BY c.relname, t.tgname
                """
            )
        ).all()
        rows = {
            table: conn.execute(
                text(f"SELECT COUNT(*), md5(COALESCE(string_agg(t::text, '|' ORDER BY t::text), '')) FROM {table} t")
            ).one()
            for table in tables
        }
    return {
        "tables": tables,
        "columns": [tuple(row) for row in columns],
        "indexes": [tuple(row) for row in indexes],
        "constraints": [tuple(row) for row in constraints],
        "triggers": [tuple(row) for row in triggers],
        "rows": {table: tuple(value) for table, value in rows.items()},
    }


def _software_objects(engine: Engine) -> dict[str, set[str]]:
    with engine.connect() as conn:
        tables = set(
            conn.execute(
                text(
                    r"""
                    SELECT table_name FROM information_schema.tables
                    WHERE table_schema = 'public' AND table_name LIKE 'software\_%'
                    """
                )
            ).scalars()
        )
        functions = set(
            conn.execute(
                text(
                    r"""
                    SELECT proname FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
                    WHERE n.nspname = 'public'
                      AND (proname LIKE '%software%')
                    """
                )
            ).scalars()
        )
        triggers = set(
            conn.execute(
                text(
                    r"""
                    SELECT t.tgname FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid
                    WHERE NOT t.tgisinternal AND c.relname LIKE 'software\_%'
                    """
                )
            ).scalars()
        )
        indexes = set(
            conn.execute(
                text(
                    r"""
                    SELECT indexname FROM pg_indexes
                    WHERE schemaname = 'public' AND tablename LIKE 'software\_%'
                    """
                )
            ).scalars()
        )
    return {"tables": tables, "functions": functions, "triggers": triggers, "indexes": indexes}


def _version(engine: Engine) -> list[str]:
    with engine.connect() as conn:
        return list(conn.execute(text("SELECT version_num FROM alembic_version")).scalars())


def _assert_ok(completed: subprocess.CompletedProcess[str]) -> None:
    assert completed.returncode == 0, completed.stderr[-3000:]


# ------------------------------------------------------------------------------ tests


@pytest.mark.integration
def test_baseline_has_no_software_objects(migration_engine: Engine):
    objects = _software_objects(migration_engine)
    assert objects["tables"] == set()
    assert objects["functions"] == set()
    assert objects["triggers"] == set()
    assert _version(migration_engine) == [PARENT]


@pytest.mark.integration
def test_upgrade_adds_only_software_objects_and_leaves_hardware_unchanged(migration_engine: Engine):
    before = _hardware_snapshot(migration_engine)
    assert "assets" in before["tables"] and "employees" in before["tables"]

    _assert_ok(_alembic("upgrade", HEAD))

    assert _version(migration_engine) == [HEAD]
    objects = _software_objects(migration_engine)
    assert objects["tables"] == SOFTWARE_TABLES
    assert SOFTWARE_FUNCTIONS <= objects["functions"]
    assert SOFTWARE_TRIGGERS <= objects["triggers"]
    assert {
        "uq_software_allocations_one_open_employee",
        "ix_software_allocations_employee_open",
        "ix_software_subscriptions_renewal_date",
        "ix_software_subscriptions_product_status",
    } <= objects["indexes"]

    after = _hardware_snapshot(migration_engine)
    assert after == before
    with migration_engine.connect() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM assets")).scalar() == 1
        assert conn.execute(text("SELECT serial_number FROM assets")).scalar() == "SN-MIG-1"


@pytest.mark.integration
def test_second_upgrade_changes_nothing(migration_engine: Engine):
    _assert_ok(_alembic("upgrade", HEAD))
    software = _software_objects(migration_engine)
    hardware = _hardware_snapshot(migration_engine)

    second = _alembic("upgrade", HEAD)

    _assert_ok(second)
    assert "Running upgrade" not in f"{second.stdout}\n{second.stderr}"
    assert _software_objects(migration_engine) == software
    assert _hardware_snapshot(migration_engine) == hardware
    assert _version(migration_engine) == [HEAD]


@pytest.mark.integration
def test_downgrade_removes_software_and_keeps_hardware(migration_engine: Engine):
    before = _hardware_snapshot(migration_engine)
    _assert_ok(_alembic("upgrade", HEAD))
    with migration_engine.begin() as conn:
        vendor_id = conn.execute(text("SELECT id FROM vendors WHERE vendor_code = 'VEN-MIG'")).scalar()
        product_id = conn.execute(
            text(
                "INSERT INTO software_products (name, vendor_id) VALUES ('Figma', :v) RETURNING id"
            ),
            {"v": vendor_id},
        ).scalar()
        conn.execute(
            text(
                """
                INSERT INTO software_history (product_id, action, description)
                VALUES (:p, 'UPDATED', 'kept until downgrade')
                """
            ),
            {"p": product_id},
        )

    _assert_ok(_alembic("downgrade", PARENT))

    assert _version(migration_engine) == [PARENT]
    objects = _software_objects(migration_engine)
    assert objects == {"tables": set(), "functions": set(), "triggers": set(), "indexes": set()}
    assert _hardware_snapshot(migration_engine) == before

    # The revision can be applied again after a downgrade.
    _assert_ok(_alembic("upgrade", HEAD))
    assert _software_objects(migration_engine)["tables"] == SOFTWARE_TABLES
    with migration_engine.connect() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM software_products")).scalar() == 0


def _insert_subscription(conn, product_id: int, seats: int | None) -> int:
    return conn.execute(
        text(
            """
            INSERT INTO software_subscriptions (
                product_id, plan_name, license_model, billing_cycle, start_date, seat_count
            ) VALUES (:p, 'Team', 'PER_USER', 'MONTHLY', DATE '2026-01-01', :seats)
            RETURNING id
            """
        ),
        {"p": product_id, "seats": seats},
    ).scalar()


@pytest.mark.integration
def test_migrated_database_enforces_seat_cap_and_one_open_employee(migration_engine: Engine):
    _assert_ok(_alembic("upgrade", HEAD))
    with migration_engine.begin() as conn:
        product_id = conn.execute(
            text("INSERT INTO software_products (name) VALUES ('Figma') RETURNING id")
        ).scalar()
        sub_id = _insert_subscription(conn, product_id, 1)
        unlimited_id = _insert_subscription(conn, product_id, None)
        employee_id = conn.execute(text("SELECT id FROM employees LIMIT 1")).scalar()
        conn.execute(
            text(
                """
                INSERT INTO software_allocations (subscription_id, target_type, employee_id, quantity)
                VALUES (:s, 'EMPLOYEE', :e, 1)
                """
            ),
            {"s": sub_id, "e": employee_id},
        )

    # A second open seat on a one-seat plan is refused by the trigger backstop.
    with pytest.raises(DBAPIError, match="exceed purchased seat count"):
        with migration_engine.begin() as conn:
            conn.execute(
                text(
                    """
                    INSERT INTO software_allocations (subscription_id, target_type, label, quantity)
                    VALUES (:s, 'SERVICE_ACCOUNT', 'ci', 1)
                    """
                ),
                {"s": sub_id},
            )
    # The same employee cannot hold two open allocations.
    with pytest.raises(IntegrityError, match="uq_software_allocations_one_open_employee"):
        with migration_engine.begin() as conn:
            conn.execute(
                text(
                    """
                    INSERT INTO software_allocations (subscription_id, target_type, employee_id, quantity)
                    VALUES (:s, 'EMPLOYEE', :e, 1)
                    """
                ),
                {"s": unlimited_id, "e": employee_id},
            )
            conn.execute(
                text(
                    """
                    INSERT INTO software_allocations (subscription_id, target_type, employee_id, quantity)
                    VALUES (:s, 'EMPLOYEE', :e, 1)
                    """
                ),
                {"s": unlimited_id, "e": employee_id},
            )
    # Unlimited plans (null seats) accept many open rows.
    with migration_engine.begin() as conn:
        for index in range(5):
            conn.execute(
                text(
                    """
                    INSERT INTO software_allocations (subscription_id, target_type, label, quantity)
                    VALUES (:s, 'SERVICE_ACCOUNT', :l, 50)
                    """
                ),
                {"s": unlimited_id, "l": f"svc-{index}"},
            )
    # Revoking frees the seat for a new row.
    with migration_engine.begin() as conn:
        conn.execute(
            text("UPDATE software_allocations SET revoked_at = NOW() WHERE subscription_id = :s"),
            {"s": sub_id},
        )
        conn.execute(
            text(
                """
                INSERT INTO software_allocations (subscription_id, target_type, label, quantity)
                VALUES (:s, 'SERVICE_ACCOUNT', 'ci', 1)
                """
            ),
            {"s": sub_id},
        )


@pytest.mark.integration
def test_migrated_database_keeps_history_cost_and_renewal_rows_immutable(migration_engine: Engine):
    _assert_ok(_alembic("upgrade", HEAD))
    with migration_engine.begin() as conn:
        product_id = conn.execute(
            text("INSERT INTO software_products (name) VALUES ('Figma') RETURNING id")
        ).scalar()
        sub_id = _insert_subscription(conn, product_id, 3)
        conn.execute(
            text(
                "INSERT INTO software_history (product_id, action, description) VALUES (:p, 'UPDATED', 'x')"
            ),
            {"p": product_id},
        )
        term_id = conn.execute(
            text(
                """
                INSERT INTO software_renewal_terms (
                    subscription_id, previous_plan_name, new_plan_name, previous_start_date,
                    new_start_date, previous_billing_cycle, new_billing_cycle, license_model, currency
                ) VALUES (:s, 'Team', 'Team', DATE '2026-01-01', DATE '2027-01-01',
                          'MONTHLY', 'MONTHLY', 'PER_USER', 'INR')
                RETURNING id
                """
            ),
            {"s": sub_id},
        ).scalar()
        conn.execute(
            text(
                """
                INSERT INTO software_cost_changes (subscription_id, source, renewal_term_id)
                VALUES (:s, 'RENEWAL', :t)
                """
            ),
            {"s": sub_id, "t": term_id},
        )

    statements = (
        ("UPDATE software_history SET description = 'changed'", "software_history is immutable"),
        ("DELETE FROM software_history", "software_history is immutable"),
        ("UPDATE software_cost_changes SET source = 'EDIT'", "software_cost_changes is immutable"),
        ("DELETE FROM software_cost_changes", "software_cost_changes is immutable"),
        ("UPDATE software_renewal_terms SET new_plan_name = 'Z'", "software_renewal_terms is immutable"),
        ("DELETE FROM software_renewal_terms", "software_renewal_terms is immutable"),
    )
    for statement, message in statements:
        with pytest.raises(DBAPIError, match=message):
            with migration_engine.begin() as conn:
                conn.execute(text(statement))
    with migration_engine.connect() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM software_history")).scalar() == 1
        assert conn.execute(text("SELECT COUNT(*) FROM software_cost_changes")).scalar() == 1
        assert conn.execute(text("SELECT COUNT(*) FROM software_renewal_terms")).scalar() == 1


@pytest.mark.integration
def test_incompatible_existing_software_table_aborts_without_changes(migration_engine: Engine):
    with migration_engine.begin() as conn:
        conn.execute(text("CREATE TABLE software_products (id SERIAL PRIMARY KEY)"))

    completed = _alembic("upgrade", HEAD)

    assert completed.returncode != 0
    assert "Cannot apply c7e4a9b2f1d8" in completed.stderr
    assert _version(migration_engine) == [PARENT]
    objects = _software_objects(migration_engine)
    assert objects["tables"] == {"software_products"}
    assert objects["functions"] == set()
    assert objects["triggers"] == set()


@pytest.mark.integration
def test_matching_existing_software_table_is_kept_and_the_rest_is_created(migration_engine: Engine):
    _assert_ok(_alembic("upgrade", HEAD))
    with migration_engine.begin() as conn:
        product_id = conn.execute(
            text("INSERT INTO software_products (name) VALUES ('Kept') RETURNING id")
        ).scalar()
        # Simulate an interrupted earlier attempt: later objects are missing.
        conn.execute(text("DROP TABLE software_attachments"))
        conn.execute(text("DROP TABLE software_history"))
        conn.execute(text("UPDATE alembic_version SET version_num = :v"), {"v": PARENT})

    _assert_ok(_alembic("upgrade", HEAD))

    assert _version(migration_engine) == [HEAD]
    assert _software_objects(migration_engine)["tables"] == SOFTWARE_TABLES
    with migration_engine.connect() as conn:
        assert conn.execute(text("SELECT name FROM software_products WHERE id = :p"), {"p": product_id}).scalar() == "Kept"
