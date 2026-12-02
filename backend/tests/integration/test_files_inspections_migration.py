"""Revision f3c9a5e7b2d4 (files, asset_inspections, app_settings) on a disposable local database."""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import DBAPIError

from tests.integration import migration_support as ms

PARENT = "e2b8f4d6a1c3"
REVISION = "f3c9a5e7b2d4"
TABLES = ("asset_inspections", "files", "app_settings")


@pytest.fixture(scope="module")
def engine():
    engine = ms.create_database()
    yield engine
    ms.drop_database(engine)


@pytest.fixture(autouse=True)
def parent_database(engine: Engine):
    ms.reset_to_parent(
        engine, PARENT, drop_tables=TABLES, drop_functions=["guard_files", "guard_asset_inspections"]
    )
    with engine.begin() as conn:
        type_id = conn.execute(text("SELECT id FROM asset_types WHERE code = 'LAPTOP'")).scalar()
        conn.execute(
            text(
                "INSERT INTO assets (asset_code, asset_type_id, brand, model, serial_number) "
                "VALUES ('AST-INS-1', :t, 'Dell', 'Latitude', 'SN-INS-1')"
            ),
            {"t": type_id},
        )
    yield


def _count(engine: Engine, sql: str) -> int:
    with engine.connect() as conn:
        return int(conn.execute(text(sql)).scalar() or 0)


@pytest.mark.integration
def test_upgrade_creates_the_tables_and_leaves_assets_alone(engine: Engine):
    ms.assert_ok(ms.alembic("upgrade", REVISION))
    assert ms.version(engine) == [REVISION]
    for table in TABLES:
        assert _count(engine, f"SELECT COUNT(*) FROM {table}") == 0
    assert _count(engine, "SELECT COUNT(*) FROM assets WHERE asset_code = 'AST-INS-1'") == 1


@pytest.mark.integration
def test_guards_protect_inspections_after_upgrade(engine: Engine):
    ms.assert_ok(ms.alembic("upgrade", REVISION))
    with engine.begin() as conn:
        asset_id = conn.execute(text("SELECT id FROM assets WHERE asset_code = 'AST-INS-1'")).scalar()
        inspection = conn.execute(
            text(
                "INSERT INTO asset_inspections (asset_id, stage, overall_condition) "
                "VALUES (:a, 'RETURN', 'Good') RETURNING id"
            ),
            {"a": asset_id},
        ).scalar()
        conn.execute(
            text(
                "INSERT INTO files (entity_type, entity_id, file_name, content_type, size_bytes, "
                "checksum_sha256, storage_key, file_data) VALUES ('inspection', :i, 'a.jpg', 'image/jpeg', 3, "
                "'abc', 'db:1', '\\x010203')"
            ),
            {"i": inspection},
        )
        # Linking a check to the return that used it is the one change allowed.
        conn.execute(
            text("UPDATE asset_inspections SET related_type = 'return', related_id = 7 WHERE id = :i"),
            {"i": inspection},
        )
    for sql in (
        "UPDATE asset_inspections SET related_id = 8",
        "DELETE FROM asset_inspections",
        "DELETE FROM files",
        "UPDATE files SET file_data = '\\x09'",
    ):
        with pytest.raises(DBAPIError):
            with engine.begin() as conn:
                conn.execute(text(sql))


@pytest.mark.integration
def test_downgrade_refuses_while_data_exists(engine: Engine):
    ms.assert_ok(ms.alembic("upgrade", REVISION))
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO app_settings (key, value) VALUES ('inspection_rules', '{}')"))
    refused = ms.alembic("downgrade", PARENT)
    assert refused.returncode != 0
    assert "Refusing to downgrade f3c9a5e7b2d4" in refused.stderr
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM app_settings"))
    ms.assert_ok(ms.alembic("downgrade", PARENT))
    assert ms.version(engine) == [PARENT]
