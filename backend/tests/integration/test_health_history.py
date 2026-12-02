"""Health changes are written to the asset history, once, with a silent baseline."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.asset import Asset, AssetHistory, AssetRepair
from app.services import asset_health
from app.services.asset_health import sync_asset_health
from app.services.health_scheduler import run_health_sync_once, seconds_until_next_run
from tests.conftest import TestingSessionLocal


def _health_entries(db: Session, asset_id: int) -> list[AssetHistory]:
    return (
        db.query(AssetHistory)
        .filter(AssetHistory.asset_id == asset_id, AssetHistory.action == "HEALTH_CHANGED")
        .order_by(AssetHistory.id)
        .all()
    )


def _stored(db: Session, asset_id: int) -> str | None:
    db.expire_all()
    return db.get(Asset, asset_id).health_status


@pytest.mark.integration
def test_first_recording_is_a_silent_baseline(db: Session, available_asset: Asset):
    available_asset.condition = "Damaged"
    db.commit()

    written = sync_asset_health(db, [available_asset.id])

    assert written == 0
    assert _stored(db, available_asset.id) == "ATTENTION"
    assert _health_entries(db, available_asset.id) == []


@pytest.mark.integration
def test_a_change_is_logged_once_with_reasons(db: Session, available_asset: Asset):
    sync_asset_health(db, [available_asset.id])
    assert _stored(db, available_asset.id) == "HEALTHY"

    asset = db.get(Asset, available_asset.id)
    asset.condition = "Beyond Repair"
    db.commit()

    assert sync_asset_health(db, [available_asset.id], performed_by="Admin User") == 1
    assert sync_asset_health(db, [available_asset.id], performed_by="Admin User") == 0

    entries = _health_entries(db, available_asset.id)
    assert len(entries) == 1
    entry = entries[0]
    assert entry.description == "Health changed from Healthy to Critical: Asset is marked Beyond Repair"
    assert entry.performed_by == "Admin User"
    assert entry.event_date == date.today()
    assert entry.metadata_json == {
        "from": "HEALTHY",
        "to": "CRITICAL",
        "reasons": ["Asset is marked Beyond Repair"],
    }
    assert _stored(db, available_asset.id) == "CRITICAL"


@pytest.mark.integration
def test_recovery_to_healthy_has_no_reason_suffix(db: Session, available_asset: Asset):
    available_asset.condition = "Damaged"
    db.commit()
    sync_asset_health(db, [available_asset.id])

    asset = db.get(Asset, available_asset.id)
    asset.condition = "Fair"
    db.commit()
    sync_asset_health(db, [available_asset.id])

    entries = _health_entries(db, available_asset.id)
    assert [entry.description for entry in entries] == ["Health changed from Attention to Healthy"]


@pytest.mark.integration
def test_moves_into_and_out_of_service_are_not_logged(
    client: TestClient, auth_headers: dict, available_asset: Asset, db: Session
):
    sync_asset_health(db, [available_asset.id])

    lost = client.post(
        "/api/lost",
        headers=auth_headers,
        json={"asset_id": available_asset.id, "lost_date": date.today().isoformat(), "reason": "Missing"},
    )
    assert lost.status_code == 200
    assert _stored(db, available_asset.id) == "OUT_OF_SERVICE"

    found = client.post(
        "/api/found",
        headers=auth_headers,
        json={"asset_id": available_asset.id, "found_date": date.today().isoformat(), "reason": "Found in store"},
    )
    assert found.status_code == 200
    assert _stored(db, available_asset.id) == "HEALTHY"
    assert _health_entries(db, available_asset.id) == []


@pytest.mark.integration
def test_completing_a_repair_that_makes_the_asset_critical_is_logged(
    client: TestClient, auth_headers: dict, available_asset: Asset, db: Session
):
    available_asset.purchase_cost = Decimal("80000.00")
    db.add_all(
        [
            AssetRepair(
                asset_id=available_asset.id,
                repair_date=date(2024, 1, day),
                problem=f"Old repair {day}",
                repair_cost=Decimal("1000.00"),
                status="Completed",
                returned_date=date(2024, 1, day),
            )
            for day in (1, 2, 3, 4)
        ]
    )
    db.commit()

    started = client.post(
        "/api/repairs",
        headers=auth_headers,
        json={
            "asset_id": available_asset.id,
            "repair_date": date.today().isoformat(),
            "problem": "Motherboard",
            "repair_cost": 1000,
        },
    )
    assert started.status_code == 201, started.text
    # Four completed repairs and an open repair: Attention, recorded as the baseline.
    assert _stored(db, available_asset.id) == "ATTENTION"

    completed = client.post(
        f"/api/repairs/{started.json()['id']}/complete",
        headers=auth_headers,
        json={"returned_date": date.today().isoformat()},
    )
    assert completed.status_code == 200, completed.text

    entries = _health_entries(db, available_asset.id)
    assert len(entries) == 1
    assert entries[0].metadata_json["from"] == "ATTENTION"
    assert entries[0].metadata_json["to"] == "CRITICAL"
    assert "5 completed repairs recorded" in entries[0].description
    assert entries[0].performed_by == "Admin User"

    detail = client.get(f"/api/assets/{available_asset.id}", headers=auth_headers).json()
    assert any(event["action"] == "HEALTH_CHANGED" for event in detail["history"])


@pytest.mark.integration
def test_reading_health_or_the_dashboard_never_writes_history(
    client: TestClient, auth_headers: dict, available_asset: Asset, db: Session
):
    sync_asset_health(db, [available_asset.id])
    asset = db.get(Asset, available_asset.id)
    asset.condition = "Damaged"
    db.commit()

    health = client.get(f"/api/assets/{available_asset.id}/health", headers=auth_headers)
    assert health.status_code == 200
    assert health.json()["status"] == "ATTENTION"
    dashboard = client.get("/api/dashboard", headers=auth_headers)
    assert dashboard.status_code == 200
    assert dashboard.json()["health_counts"]["attention"] == 1

    assert _health_entries(db, available_asset.id) == []
    assert _stored(db, available_asset.id) == "HEALTHY"


@pytest.mark.integration
def test_daily_job_records_time_driven_changes_as_system(db: Session, available_asset: Asset):
    sync_asset_health(db, [available_asset.id])
    asset = db.get(Asset, available_asset.id)
    asset.condition = "Damaged"
    db.commit()

    # The job opens and closes its own session, as it does in production.
    assert run_health_sync_once(TestingSessionLocal) == 1
    db.expire_all()
    entries = _health_entries(db, available_asset.id)
    assert len(entries) == 1
    assert entries[0].performed_by == "System"
    assert entries[0].event_date == date.today()


@pytest.mark.unit
def test_daily_job_waits_until_the_next_run_time():
    before = datetime(2026, 3, 10, 0, 10)
    after = datetime(2026, 3, 10, 9, 0)
    assert seconds_until_next_run(before) == 5 * 60
    assert seconds_until_next_run(after) == (15 * 60 + 15) * 60


@pytest.mark.integration
def test_recording_failure_never_breaks_an_action(
    client: TestClient, auth_headers: dict, available_asset: Asset, db: Session, monkeypatch
):
    sync_asset_health(db, [available_asset.id])

    def broken(*_args, **_kwargs):
        raise RuntimeError("history is unavailable")

    monkeypatch.setattr(asset_health, "append_history", broken)
    asset = db.get(Asset, available_asset.id)
    asset.condition = "Damaged"
    db.commit()

    assert sync_asset_health(db, [available_asset.id]) == 0
    # The failed recording rolled back, so the level is retried next time.
    assert _stored(db, available_asset.id) == "HEALTHY"

    response = client.post(
        "/api/lost",
        headers=auth_headers,
        json={"asset_id": available_asset.id, "lost_date": date.today().isoformat(), "reason": "Missing"},
    )
    assert response.status_code == 200
    db.expire_all()
    assert db.get(Asset, available_asset.id).status == "LOST"


@pytest.mark.integration
def test_sync_without_ids_covers_every_asset(
    db: Session, available_asset: Asset, monitor_asset: Asset
):
    sync_asset_health(db)

    assert _stored(db, available_asset.id) is not None
    assert _stored(db, monitor_asset.id) is not None
