"""Guards for the company database and for tests.

Development may open the configured database. Tests stay local. Schema patches
and seed data stay off the company database unless this process is the VM.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.core.database_safety import (
    allows_automatic_maintenance,
    enforce_runtime_database,
    enforce_test_database,
)

_REPO_ROOT = Path(__file__).resolve().parents[3]


@pytest.mark.unit
def test_development_can_open_the_configured_company_database():
    enforce_runtime_database("192.168.1.160", "asset_tracking", "development")
    enforce_runtime_database("192.168.1.160", "local_app", "development")
    enforce_runtime_database("10.0.0.8", "asset_tracking", "development")
    enforce_runtime_database("127.0.0.1", "asset_tracking", "development")
    enforce_runtime_database("127.0.0.1", "ams_local_dev", "development")


@pytest.mark.unit
def test_company_database_skips_schema_seed_and_maintenance():
    assert allows_automatic_maintenance("192.168.1.160", "asset_tracking", "development") is False
    assert allows_automatic_maintenance("192.168.1.160", "other_db", "development") is False
    assert allows_automatic_maintenance("10.0.0.8", "asset_tracking", "development") is False
    assert allows_automatic_maintenance("127.0.0.1", "asset_tracking", "development") is True
    assert allows_automatic_maintenance("127.0.0.1", "ams_local_dev", "development") is True
    assert allows_automatic_maintenance("192.168.1.160", "asset_tracking", "production") is True


@pytest.mark.unit
def test_lifespan_skips_schema_seed_and_maintenance_for_the_company_database(monkeypatch):
    import asyncio

    import app.main as main

    calls: list[str] = []
    monkeypatch.setattr(main, "apply_pending_schema", lambda _engine: calls.append("schema"))
    monkeypatch.setattr(main, "run_seed", lambda _db: calls.append("seed"))
    monkeypatch.setattr(main, "sync_asset_health", lambda _db: calls.append("health"))
    monkeypatch.setattr(main, "sync_open_assignment_locations", lambda _db: calls.append("locations"))

    async def _daily(_session_factory):
        calls.append("daily")

    monkeypatch.setattr(main, "run_daily_health_sync", _daily)

    async def _emails(_session_factory):
        calls.append("emails")

    # The email job sends queued vendor emails and reminders; it must never run
    # from a development PC pointed at the company database.
    monkeypatch.setattr(main, "run_email_jobs", _emails)
    monkeypatch.setattr(main, "allows_automatic_maintenance", lambda *_args: False)

    async def _start() -> None:
        async with main.lifespan(None):
            pass

    asyncio.run(_start())
    assert calls == []


@pytest.mark.unit
def test_lifespan_still_maintains_a_local_database(monkeypatch):
    import asyncio

    import app.main as main

    calls: list[str] = []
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
    monkeypatch.setattr(main, "allows_automatic_maintenance", lambda *_args: True)

    async def _start() -> None:
        async with main.lifespan(None):
            pass

    asyncio.run(_start())
    assert calls == ["schema", "seed", "health", "locations", "daily", "daily"]  # health job and email job


@pytest.mark.unit
def test_launcher_does_not_require_production_access_flags():
    start = (_REPO_ROOT / "start.js").read_text(encoding="utf-8")
    vm = (_REPO_ROOT / "start-vm.js").read_text(encoding="utf-8")
    assert "--allow-production-db" not in start
    assert "--allow-production-writes" not in start
    assert "LOCAL_PRODUCTION_ACCESS" not in start
    assert "LOCAL_PRODUCTION_WRITE_CONFIRM" not in start
    assert "default_transaction_read_only" not in start
    assert "APP_ENV: 'production'" in start
    assert "APP_MODE" in vm
    assert "production" in vm


@pytest.mark.unit
def test_production_requires_a_long_secret_and_may_use_its_database():
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        enforce_runtime_database("192.168.1.160", "asset_tracking", "production", secret_key="short")
    enforce_runtime_database("192.168.1.160", "asset_tracking", "production", secret_key="x" * 32)


@pytest.mark.unit
def test_tests_only_use_a_local_database():
    with pytest.raises(RuntimeError, match="localhost"):
        enforce_test_database("192.168.1.160", "local_app")
    with pytest.raises(RuntimeError, match="asset_tracking"):
        enforce_test_database("127.0.0.1", "asset_tracking")
    enforce_test_database("localhost", "local_app")
