"""Production startup must match this release's Alembic head before it writes.

These tests never open a database connection. The revision read is a fake
connection, and a connection failure is raised before any driver call.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from sqlalchemy.exc import OperationalError

from app.core.database_revision import (
    ProductionRevisionError,
    _execute_allowed,
    ensure_production_database_revision,
    release_head,
)

HEAD = "d4f6a8c0e2b5"
PARENT = "f2a8c6b1e4d7"
_WRITE_WORDS = ("INSERT", "UPDATE", "DELETE", "ALTER", "CREATE", "DROP", "TRUNCATE", "GRANT")


class _Result:
    def __init__(self, rows: list[object]) -> None:
        self._rows = rows

    def first(self) -> object | None:
        return self._rows[0] if self._rows else None

    def scalars(self) -> _Result:
        return self

    def all(self) -> list[object]:
        return list(self._rows)


class _Connection:
    def __init__(self, *, table_exists: bool, revisions: tuple[str, ...] = ()) -> None:
        self.table_exists = table_exists
        self.revisions = revisions
        self.statements: list[str] = []
        self.rolled_back = False
        self.committed = False

    def exec_driver_sql(self, sql: str, *args: object, **kwargs: object) -> _Result:
        self.statements.append(sql)
        upper = sql.strip().upper()
        if any(upper.startswith(word) for word in _WRITE_WORDS):
            raise AssertionError(sql)
        if sql == "BEGIN READ ONLY":
            return _Result([])
        if "information_schema.tables" in sql:
            return _Result([(1,)] if self.table_exists else [])
        if "version_num" in sql:
            return _Result(list(self.revisions))
        raise AssertionError(sql)

    def rollback(self) -> None:
        self.rolled_back = True

    def commit(self) -> None:
        self.committed = True
        raise AssertionError("revision check must not commit")


class _Engine:
    def __init__(self, connection: _Connection) -> None:
        self.connection = connection
        self.connect_calls = 0

    def connect(self) -> _Engine:
        self.connect_calls += 1
        return self

    def __enter__(self) -> _Connection:
        return self.connection

    def __exit__(self, *args: object) -> bool:
        return False


class _ClosedEngine:
    def __init__(self) -> None:
        self.connect_calls = 0

    def connect(self) -> object:
        self.connect_calls += 1
        raise OperationalError("CONNECT", {}, Exception("connection refused"))


def _install_startup(monkeypatch: pytest.MonkeyPatch, engine: object, app_env: str) -> list[str]:
    import app.main as main

    calls: list[str] = []

    def _refuse_upgrade(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("Alembic upgrade must not run at startup")

    monkeypatch.setattr("alembic.command.upgrade", _refuse_upgrade)
    monkeypatch.setattr(main.settings, "app_env", app_env)
    # Existing cases try once. Retry coverage lives in test_db_startup_retry.py.
    monkeypatch.setattr(main.settings, "db_startup_timeout_seconds", 0)
    monkeypatch.setattr(main.settings, "db_startup_retry_initial_seconds", 0)
    monkeypatch.setattr(main.settings, "db_startup_retry_max_seconds", 0)
    monkeypatch.setattr(main, "engine", engine)
    monkeypatch.setattr(main, "apply_pending_schema", lambda _engine: calls.append("schema"))
    monkeypatch.setattr(main, "run_seed", lambda _db: calls.append("seed"))
    monkeypatch.setattr(main, "sync_asset_health", lambda _db: calls.append("health"))
    monkeypatch.setattr(main, "sync_open_assignment_locations", lambda _db: calls.append("locations"))

    class _Session:
        def close(self) -> None:
            return None

    monkeypatch.setattr(main, "SessionLocal", lambda: _Session())

    def _create_task(coro):
        calls.append("daily")
        coro.close()

        class _Task:
            def cancel(self) -> bool:
                return False

            def __await__(self):
                async def _finished() -> None:
                    return None

                return _finished().__await__()

        return _Task()

    monkeypatch.setattr(main.asyncio, "create_task", _create_task)
    return calls


def _enter_lifespan() -> None:
    import app.main as main

    async def _start() -> None:
        async with main.lifespan(None):
            pass

    asyncio.run(_start())


def _assert_read_only(connection: _Connection) -> None:
    assert connection.statements
    assert connection.statements[0] == "BEGIN READ ONLY"
    assert connection.rolled_back is True
    assert connection.committed is False
    for sql in connection.statements:
        upper = sql.strip().upper()
        assert upper == "BEGIN READ ONLY" or upper.startswith("SELECT")
        assert not any(upper.startswith(word) for word in _WRITE_WORDS)


@pytest.mark.unit
def test_release_head_is_the_shipped_migration_head():
    assert release_head() == HEAD


@pytest.mark.unit
@pytest.mark.parametrize(
    ("table_exists", "revisions", "match"),
    [
        (False, (), "no Alembic revision"),
        (True, (), "no Alembic revision"),
        (True, (PARENT,), "behind"),
        (True, ("not-a-real-revision",), "unrecognized"),
        (True, (HEAD, PARENT), "multiple Alembic revisions"),
    ],
)
def test_production_startup_aborts_before_writes_when_revision_does_not_match(
    monkeypatch: pytest.MonkeyPatch,
    table_exists: bool,
    revisions: tuple[str, ...],
    match: str,
):
    connection = _Connection(table_exists=table_exists, revisions=revisions)
    engine = _Engine(connection)
    calls = _install_startup(monkeypatch, engine, "production")

    with pytest.raises(ProductionRevisionError, match=match) as raised:
        _enter_lifespan()

    assert "was not modified" in str(raised.value)
    assert "not run automatically" in str(raised.value)
    assert calls == []
    assert engine.connect_calls == 1
    _assert_read_only(connection)


@pytest.mark.unit
def test_unmigrated_production_database_aborts_before_any_writes(monkeypatch: pytest.MonkeyPatch):
    connection = _Connection(table_exists=False)
    engine = _Engine(connection)
    calls = _install_startup(monkeypatch, engine, "production")

    with pytest.raises(ProductionRevisionError, match="no Alembic revision"):
        _enter_lifespan()

    assert calls == []
    assert "version_num" not in " ".join(connection.statements)
    _assert_read_only(connection)


@pytest.mark.unit
@pytest.mark.parametrize("app_env", ["production", " Production "])
def test_matching_production_revision_passes_the_guard(monkeypatch: pytest.MonkeyPatch, app_env: str):
    connection = _Connection(table_exists=True, revisions=(HEAD,))
    engine = _Engine(connection)
    calls = _install_startup(monkeypatch, engine, app_env)

    _enter_lifespan()

    assert calls == ["schema", "seed", "health", "locations", "daily", "daily"]  # health job and email job
    assert engine.connect_calls == 1
    _assert_read_only(connection)
    assert any("version_num" in sql for sql in connection.statements)


@pytest.mark.unit
def test_database_connection_failure_aborts_startup_before_writes(monkeypatch: pytest.MonkeyPatch):
    engine = _ClosedEngine()
    calls = _install_startup(monkeypatch, engine, "production")

    with pytest.raises(ProductionRevisionError, match="connection failed") as raised:
        _enter_lifespan()

    assert "was not modified" in str(raised.value)
    assert calls == []
    assert engine.connect_calls == 1


@pytest.mark.unit
def test_read_failure_after_connect_aborts_startup_before_writes(monkeypatch: pytest.MonkeyPatch):
    class _Broken(_Connection):
        def exec_driver_sql(self, sql: str, *args: object, **kwargs: object) -> _Result:
            self.statements.append(sql)
            raise OperationalError(sql, {}, Exception("server closed the connection"))

    connection = _Broken(table_exists=True, revisions=(HEAD,))
    engine = _Engine(connection)
    calls = _install_startup(monkeypatch, engine, "production")

    with pytest.raises(ProductionRevisionError, match="connection failed"):
        _enter_lifespan()

    assert calls == []
    assert connection.rolled_back is True
    assert connection.committed is False


@pytest.mark.unit
def test_multiple_release_heads_abort_before_connecting(tmp_path: Path):
    versions = tmp_path / "versions"
    versions.mkdir()
    for revision in ("aaaabbbbcccc", "ddddeeeeffff"):
        (versions / f"{revision}.py").write_text(
            f'revision = "{revision}"\ndown_revision = None\n',
            encoding="utf-8",
        )
    engine = _ClosedEngine()

    with pytest.raises(ProductionRevisionError, match="multiple Alembic heads") as raised:
        ensure_production_database_revision(engine, script_location=tmp_path)

    assert "was not modified" in str(raised.value)
    assert engine.connect_calls == 0


@pytest.mark.unit
def test_unexpected_sql_is_refused_before_it_is_sent():
    class _Conn:
        def exec_driver_sql(self, sql: str, *args: object, **kwargs: object) -> _Result:
            raise AssertionError(sql)

    with pytest.raises(ProductionRevisionError, match="unexpected SQL"):
        _execute_allowed(_Conn(), "DELETE FROM alembic_version")
