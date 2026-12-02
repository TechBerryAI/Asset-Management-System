"""Run one Alembic revision against a disposable local database.

The baseline is the schema.sql snapshot with the revision's own objects removed,
stamped at the revision's parent. The application database is never used: the
database name is fixed below and the host must be local (enforced by conftest).
"""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Iterable
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL, Engine

from app.core.config import get_settings
from app.core.database_safety import enforce_test_database
from app.schema_upgrade import sql_statements

BACKEND = Path(__file__).resolve().parents[2]
MIGRATION_DB = "asset_tracking_revision_test"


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


def _scrub(output: str) -> str:
    password = get_settings().db_password
    return output.replace(password, "***") if password else output


def admin_engine() -> Engine:
    settings = get_settings()
    enforce_test_database(settings.db_host, settings.db_name)
    if settings.db_name == MIGRATION_DB:
        raise RuntimeError("Refusing to use the application database for migration tests")
    return create_engine(_url("postgres"), pool_pre_ping=True, isolation_level="AUTOCOMMIT")


def create_database() -> Engine:
    admin = admin_engine()
    with admin.connect() as conn:
        conn.execute(text(f"DROP DATABASE IF EXISTS {MIGRATION_DB} WITH (FORCE)"))
        conn.execute(text(f"CREATE DATABASE {MIGRATION_DB}"))
    admin.dispose()
    return create_engine(_url(MIGRATION_DB), pool_pre_ping=True)


def drop_database(engine: Engine) -> None:
    engine.dispose()
    admin = admin_engine()
    with admin.connect() as conn:
        conn.execute(text(f"DROP DATABASE IF EXISTS {MIGRATION_DB} WITH (FORCE)"))
    admin.dispose()


def reset_to_parent(
    engine: Engine,
    parent: str,
    *,
    drop_tables: Iterable[str] = (),
    drop_functions: Iterable[str] = (),
    drop_columns: Iterable[tuple[str, str]] = (),
) -> None:
    """schema.sql without the revision's objects, stamped at its parent."""
    with engine.connect() as conn:
        if conn.execute(text("SELECT current_database()")).scalar() != MIGRATION_DB:
            raise RuntimeError("Refusing to reset a database that is not the migration test database")
    script = (BACKEND / "schema.sql").read_text(encoding="utf-8")
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA IF EXISTS public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
        for statement in sql_statements(script):
            conn.exec_driver_sql(statement)
        for table in drop_tables:
            conn.execute(text(f"DROP TABLE IF EXISTS {table} CASCADE"))
        for function in drop_functions:
            conn.execute(text(f"DROP FUNCTION IF EXISTS {function}() CASCADE"))
        for table, column in drop_columns:
            conn.execute(text(f"ALTER TABLE {table} DROP COLUMN IF EXISTS {column} CASCADE"))
        conn.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL PRIMARY KEY)"))
        conn.execute(text("INSERT INTO alembic_version (version_num) VALUES (:v)"), {"v": parent})


def alembic(*args: str) -> subprocess.CompletedProcess[str]:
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


def version(engine: Engine) -> list[str]:
    with engine.connect() as conn:
        return [r[0] for r in conn.execute(text("SELECT version_num FROM alembic_version"))]


def assert_ok(completed: subprocess.CompletedProcess[str]) -> None:
    assert completed.returncode == 0, completed.stderr[-3000:]
