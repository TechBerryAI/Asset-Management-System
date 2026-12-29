"""Apply idempotent SQL patches before the ORM touches the database.

An existing database created from an older schema.sql does not gain new columns
until those patches run. Startup applies them so seed and request queries do not
fail with "column does not exist".

Lifecycle columns are not in this list. Alembic revision e8c1a4f2b7d9 owns
useful_life_years, the useful-life check, and the three asset date columns.
"""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import text
from sqlalchemy.engine import Connection, Engine

SQL_DIR = Path(__file__).resolve().parent.parent / "sql"
# Additive patches only. add_team_assignments.sql also drops and recreates
# reporting views, so it stays a manual patch instead of running on every start.
PATCH_FILES = (
    "add_warranty_attachments.sql",
    "allow_asset_delete.sql",
    "default_useful_life.sql",
    "default_useful_life_v2.sql",
    "health_tracking.sql",
    "rename_poe_switch.sql",
    "repair_cancellation.sql",
    "user_token_version.sql",
    "photo_override_history.sql",
    "server_room_history.sql",
    "server_room_in_use.sql",
    "software_product_version.sql",
    "employee_removed_at.sql",
)


def sql_statements(script: str) -> list[str]:
    """Split a PostgreSQL script into statements, keeping DO $$ blocks intact."""
    statements: list[str] = []
    buffer: list[str] = []
    in_dollar = False
    for line in script.splitlines():
        stripped = line.strip()
        if not in_dollar and (not stripped or stripped.startswith("--")):
            continue
        if stripped.count("$$") % 2 == 1:
            in_dollar = not in_dollar
        buffer.append(line)
        if in_dollar or not stripped.endswith(";"):
            continue
        statement = "\n".join(buffer).strip().rstrip(";").strip()
        buffer = []
        if statement and statement.upper() not in {"BEGIN", "COMMIT"}:
            statements.append(statement)
    trailing = "\n".join(buffer).strip().rstrip(";").strip()
    if trailing and trailing.upper() not in {"BEGIN", "COMMIT"}:
        statements.append(trailing)
    return statements


def _tables_exist(conn: Connection) -> bool:
    row = conn.execute(
        text(
            "SELECT 1 FROM information_schema.tables "
            "WHERE table_schema = 'public' AND table_name = 'asset_types'"
        )
    ).first()
    return row is not None


def apply_pending_schema(engine: Engine) -> list[str]:
    """Run known SQL patches when the core tables already exist.

    Returns the patch filenames that were applied. An empty database is left
    alone so schema.sql remains the way to create the first tables.
    """
    applied: list[str] = []
    with engine.begin() as conn:
        if not _tables_exist(conn):
            return applied
        for name in PATCH_FILES:
            for statement in sql_statements((SQL_DIR / name).read_text(encoding="utf-8")):
                # psycopg2 treats % as a parameter marker. %% keeps PostgreSQL format().
                conn.exec_driver_sql(statement.replace("%", "%%"))
            applied.append(name)
    return applied
