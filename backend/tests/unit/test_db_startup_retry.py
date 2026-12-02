"""Production startup waits out a brief network failure and does not write.

No test opens a real database. Connection errors are raised by a fake engine.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from sqlalchemy.exc import OperationalError

from app.core.database_revision import ProductionRevisionError
from app.core.db_startup import is_transient_database_error, wait_for_production_revision
from tests.unit.test_production_revision_guard import (
    HEAD,
    _Connection,
    _Engine,
    _install_startup,
)

HOST = "192.168.1.160"
PORT = 5432


class _Clock:
    def __init__(self) -> None:
        self.now = 0.0
        self.slept: list[float] = []

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


class _FlakyEngine:
    """Fails with a network error, then serves one read-only revision read."""

    def __init__(self, failures: int, message: str = "No route to host") -> None:
        self.failures = failures
        self.message = message
        self.connection = _Connection(table_exists=True, revisions=(HEAD,))
        self.connect_calls = 0
        self.disposed = 0

    def connect(self) -> _FlakyEngine:
        self.connect_calls += 1
        if self.connect_calls <= self.failures:
            raise OperationalError("CONNECT", {}, Exception(self.message))
        return self

    def __enter__(self) -> _Connection:
        return self.connection

    def __exit__(self, *_args: object) -> bool:
        return False

    def dispose(self) -> None:
        self.disposed += 1


def _refused(message: str = "connection refused") -> OperationalError:
    return OperationalError("CONNECT", {}, Exception(message))


def _wait(engine: object, clock: _Clock, **overrides: float) -> str:
    options = {
        "timeout": 30,
        "initial_delay": 1,
        "max_delay": 8,
    }
    options.update(overrides)
    return wait_for_production_revision(
        engine,  # type: ignore[arg-type]
        host=HOST,
        port=PORT,
        sleep=clock.sleep,
        monotonic=clock.monotonic,
        random_unit=lambda: 0,
        **options,
    )


@pytest.mark.unit
def test_database_connection_succeeds_on_the_first_attempt():
    engine = _FlakyEngine(0)
    clock = _Clock()

    assert _wait(engine, clock, timeout=10) == HEAD

    assert engine.connect_calls == 1
    assert engine.disposed == 0
    assert clock.slept == []
    assert engine.connection.committed is False
    assert engine.connection.rolled_back is True


@pytest.mark.unit
def test_one_transient_network_error_is_followed_by_success():
    engine = _FlakyEngine(1, "No route to host")
    clock = _Clock()

    assert _wait(engine, clock) == HEAD

    assert engine.connect_calls == 2
    assert engine.disposed == 1
    assert clock.slept == [1]
    assert engine.connection.statements[0] == "BEGIN READ ONLY"


@pytest.mark.unit
def test_several_transient_errors_then_succeed_within_the_timeout():
    engine = _FlakyEngine(3, "connection timed out")
    clock = _Clock()

    assert _wait(engine, clock, timeout=20, initial_delay=1, max_delay=4) == HEAD

    assert engine.connect_calls == 4
    assert engine.disposed == 3
    assert clock.slept == [1, 2, 4]
    assert clock.now < 20


@pytest.mark.unit
def test_retry_timeout_fails_without_writing():
    engine = _FlakyEngine(20, "No route to host")
    clock = _Clock()

    with pytest.raises(ProductionRevisionError, match="stayed unreachable") as raised:
        _wait(engine, clock, timeout=3, initial_delay=1, max_delay=2)

    message = str(raised.value)
    assert "was not modified" in message
    assert "not run automatically" in message
    assert "192.168.1.160" in message
    assert engine.connection.statements == []
    assert engine.connection.committed is False
    assert clock.now >= 3


@pytest.mark.unit
def test_authentication_failure_is_not_retried():
    engine = _FlakyEngine(5, 'password authentication failed for user "postgres"')
    clock = _Clock()

    with pytest.raises(ProductionRevisionError, match="connection failed"):
        _wait(engine, clock, timeout=60)

    assert engine.connect_calls == 1
    assert engine.disposed == 0
    assert clock.slept == []


@pytest.mark.unit
def test_missing_database_is_not_retried():
    engine = _FlakyEngine(5, 'database "asset_tracking" does not exist')
    clock = _Clock()

    with pytest.raises(ProductionRevisionError):
        _wait(engine, clock, timeout=60)

    assert engine.connect_calls == 1
    assert clock.slept == []


@pytest.mark.unit
def test_revision_mismatch_is_not_suppressed_or_retried():
    connection = _Connection(table_exists=True, revisions=("d5a9c3e7b1f2",))
    engine = _Engine(connection)
    clock = _Clock()

    with pytest.raises(ProductionRevisionError, match="behind") as raised:
        _wait(engine, clock, timeout=60)

    assert "was not modified" in str(raised.value)
    assert engine.connect_calls == 1
    assert clock.slept == []
    assert connection.committed is False


@pytest.mark.unit
def test_retry_failure_does_not_run_migrations_or_startup_writes(monkeypatch: pytest.MonkeyPatch):
    engine = _FlakyEngine(10, "No route to host")
    calls = _install_startup(monkeypatch, engine, "production")
    import app.main as main

    clock = _Clock()
    monkeypatch.setattr(main.settings, "db_startup_timeout_seconds", 3)
    monkeypatch.setattr(main.settings, "db_startup_retry_initial_seconds", 1)
    monkeypatch.setattr(main.settings, "db_startup_retry_max_seconds", 2)
    monkeypatch.setattr("app.core.db_startup.time.sleep", clock.sleep)
    monkeypatch.setattr("app.core.db_startup.time.monotonic", clock.monotonic)
    monkeypatch.setattr("app.core.db_startup.random.random", lambda: 0)

    with pytest.raises(ProductionRevisionError, match="stayed unreachable"):
        asyncio.run(_enter())

    assert calls == []
    assert engine.connection.statements == []
    assert engine.connection.committed is False


def _enter() -> None:
    import app.main as main

    async def _start() -> None:
        async with main.lifespan(None):
            pass

    return _start()


@pytest.mark.unit
def test_lifespan_retries_then_validates_revision_before_writes(monkeypatch: pytest.MonkeyPatch):
    engine = _FlakyEngine(2, "No route to host")
    calls = _install_startup(monkeypatch, engine, "production")
    import app.main as main

    monkeypatch.setattr(main.settings, "db_startup_timeout_seconds", 30)
    monkeypatch.setattr(main.settings, "db_startup_retry_initial_seconds", 0)
    monkeypatch.setattr(main.settings, "db_startup_retry_max_seconds", 0)
    monkeypatch.setattr("app.core.db_startup.time.sleep", lambda _seconds: None)

    asyncio.run(_enter())

    assert engine.connect_calls == 3
    assert calls == ["schema", "seed", "health", "locations", "daily", "daily"]  # health job and email job
    assert engine.connection.rolled_back is True
    assert engine.connection.committed is False


@pytest.mark.unit
def test_zero_timeout_does_not_hide_a_connection_failure():
    engine = _FlakyEngine(3, "connection refused")
    clock = _Clock()

    with pytest.raises(ProductionRevisionError, match="connection failed"):
        _wait(engine, clock, timeout=0)

    assert engine.connect_calls == 1
    assert clock.slept == []


@pytest.mark.unit
def test_health_stays_unavailable_when_the_database_connect_fails(monkeypatch: pytest.MonkeyPatch):
    import app.main as main

    class _Down:
        def connect(self) -> object:
            raise OperationalError("SELECT 1", {}, Exception("No route to host"))

    monkeypatch.setattr(main, "engine", _Down())
    response = main.health()

    assert response.status_code == 503
    assert response.body
    body = response.body.decode()
    assert "Database is unavailable (503)" in body
    assert "password" not in body.lower()
    assert "192.168" not in body


@pytest.mark.unit
def test_transient_and_permanent_errors_are_classified():
    refused = ProductionRevisionError("connection failed") 
    refused.__cause__ = _refused("No route to host")
    assert is_transient_database_error(refused) is True

    denied = ProductionRevisionError("connection failed")
    denied.__cause__ = _refused("password authentication failed")
    assert is_transient_database_error(denied) is False

    assert is_transient_database_error(ProductionRevisionError("revision is behind")) is False


@pytest.mark.unit
def test_dispose_failure_does_not_skip_the_next_attempt():
    class _DisposeFails(_FlakyEngine):
        def dispose(self) -> None:
            super().dispose()
            raise RuntimeError("pool already closed")

    engine = _DisposeFails(1, "connection reset by peer")
    clock = _Clock()

    assert _wait(engine, clock, initial_delay=0, max_delay=0) == HEAD
    assert engine.connect_calls == 2


@pytest.mark.unit
def test_systemd_drop_in_keeps_the_production_command_and_widens_restarts():
    text = (
        Path(__file__).resolve().parents[3] / "deploy" / "systemd" / "zz-internal-http.conf"
    ).read_text(encoding="utf-8")
    assert "ExecStart=/usr/bin/node start-vm.js" in text
    assert "npm run dev" not in text
    assert "APP_MODE=production" in text
    assert "WEB_HOST=192.168.1.128" in text
    assert "WEB_PORT=5173" in text
    assert "Restart=on-failure" in text
    assert "RestartSec=20" in text
    assert "StartLimitIntervalSec=900" in text
    assert "StartLimitBurst=6" in text
    assert "API_PORT=" in text
