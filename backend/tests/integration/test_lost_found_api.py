"""Mark an asset lost, mark it found, and how other actions treat a lost asset."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.asset import Asset, AssetAssignment, AssetHistory
from tests.fixtures.users import _login_headers


def _lose(client: TestClient, headers: dict, asset_id: int, **overrides):
    body = {
        "asset_id": asset_id,
        "lost_date": date.today().isoformat(),
        "reason": "Left in a taxi",
        **overrides,
    }
    return client.post("/api/lost", headers=headers, json=body)


def _find(client: TestClient, headers: dict, asset_id: int, **overrides):
    body = {
        "asset_id": asset_id,
        "found_date": date.today().isoformat(),
        "reason": "Returned by the taxi company",
        **overrides,
    }
    return client.post("/api/found", headers=headers, json=body)


def _actions(db: Session, asset_id: int) -> list[str]:
    return [
        row.action
        for row in db.query(AssetHistory)
        .filter(AssetHistory.asset_id == asset_id)
        .order_by(AssetHistory.id)
        .all()
    ]


@pytest.mark.integration
def test_mark_lost_closes_the_assignment_and_records_history(
    client: TestClient, auth_headers: dict, assigned_asset: Asset, db: Session
):
    response = _lose(client, auth_headers, assigned_asset.id, remarks="Reported by employee")
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "LOST"

    db.expire_all()
    asset = db.get(Asset, assigned_asset.id)
    assert asset.status == "LOST"
    assert asset.lost_at == date.today()
    assert asset.lost_reason == "Left in a taxi"
    assert "Reported by employee" in (asset.notes or "")
    open_assignments = (
        db.query(AssetAssignment)
        .filter(AssetAssignment.asset_id == asset.id, AssetAssignment.returned_date.is_(None))
        .count()
    )
    assert open_assignments == 0

    entry = (
        db.query(AssetHistory)
        .filter(AssetHistory.asset_id == asset.id, AssetHistory.action == "LOST")
        .one()
    )
    assert entry.from_employee_id is not None
    assert entry.event_date == date.today()
    assert "Left in a taxi" in entry.description
    assert "Last with" in entry.description

    detail = client.get(f"/api/assets/{asset.id}", headers=auth_headers).json()
    assert detail["lost_at"] == date.today().isoformat()
    assert detail["lost_reason"] == "Left in a taxi"
    assert detail["current_assignment"] is None

    health = client.get(f"/api/assets/{asset.id}/health", headers=auth_headers).json()
    assert health["status"] == "OUT_OF_SERVICE"
    assert health["reasons"] == ["Asset is marked Lost"]


@pytest.mark.integration
def test_mark_lost_works_for_an_available_asset(
    client: TestClient, auth_headers: dict, available_asset: Asset
):
    response = _lose(client, auth_headers, available_asset.id)
    assert response.status_code == 200, response.text


@pytest.mark.integration
def test_mark_lost_rejects_invalid_states_and_input(
    client: TestClient,
    auth_headers: dict,
    available_asset: Asset,
    under_repair_asset: Asset,
    dumped_asset: Asset,
):
    under_repair = _lose(client, auth_headers, under_repair_asset.id)
    assert under_repair.status_code == 400
    assert "Complete or cancel the open repair" in under_repair.json()["detail"]

    assert _lose(client, auth_headers, dumped_asset.id).status_code == 400

    future = _lose(
        client, auth_headers, available_asset.id, lost_date=(date.today() + timedelta(days=1)).isoformat()
    )
    assert future.status_code == 422

    blank = _lose(client, auth_headers, available_asset.id, reason="   ")
    assert blank.status_code == 422

    assert _lose(client, auth_headers, 999999).status_code == 404

    assert _lose(client, auth_headers, available_asset.id).status_code == 200
    again = _lose(client, auth_headers, available_asset.id)
    assert again.status_code == 400
    assert again.json()["detail"] == "Asset is already marked lost"


@pytest.mark.integration
def test_lost_date_cannot_be_before_the_current_assignment(
    client: TestClient, auth_headers: dict, assigned_asset: Asset
):
    response = _lose(client, auth_headers, assigned_asset.id, lost_date="2025-01-15")
    assert response.status_code == 400
    assert "assignment date" in response.json()["detail"]


@pytest.mark.integration
def test_mark_found_returns_the_asset_to_available(
    client: TestClient, auth_headers: dict, assigned_asset: Asset, db: Session
):
    lost_on = date.today() - timedelta(days=3)
    assert _lose(client, auth_headers, assigned_asset.id, lost_date=lost_on.isoformat()).status_code == 200

    response = _find(client, auth_headers, assigned_asset.id, condition="Fair", remarks="Found in office")
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "AVAILABLE"

    db.expire_all()
    asset = db.get(Asset, assigned_asset.id)
    assert asset.status == "AVAILABLE"
    assert asset.lost_at is None
    assert asset.lost_reason is None
    assert asset.condition == "Fair"

    entry = (
        db.query(AssetHistory)
        .filter(AssetHistory.asset_id == asset.id, AssetHistory.action == "FOUND")
        .one()
    )
    assert entry.metadata_json["lost_reason"] == "Left in a taxi"
    assert entry.metadata_json["lost_at"] == lost_on.isoformat()
    assert _actions(db, asset.id)[-2:] == ["LOST", "FOUND"]

    # A found asset can be assigned again.
    health = client.get(f"/api/assets/{asset.id}/health", headers=auth_headers).json()
    assert health["status"] != "OUT_OF_SERVICE"


@pytest.mark.integration
def test_mark_found_keeps_condition_when_none_is_given(
    client: TestClient, auth_headers: dict, available_asset: Asset, db: Session
):
    available_asset.condition = "Refurbished"
    db.commit()
    assert _lose(client, auth_headers, available_asset.id).status_code == 200

    assert _find(client, auth_headers, available_asset.id, condition="").status_code == 200

    db.expire_all()
    assert db.get(Asset, available_asset.id).condition == "Refurbished"


@pytest.mark.integration
def test_mark_found_rejects_invalid_requests(
    client: TestClient, auth_headers: dict, available_asset: Asset
):
    not_lost = _find(client, auth_headers, available_asset.id)
    assert not_lost.status_code == 400
    assert not_lost.json()["detail"] == "Only a lost asset can be marked found"

    assert _lose(client, auth_headers, available_asset.id).status_code == 200
    before_lost = _find(
        client, auth_headers, available_asset.id, found_date=(date.today() - timedelta(days=1)).isoformat()
    )
    assert before_lost.status_code == 400
    assert "before the lost date" in before_lost.json()["detail"]

    bad_condition = _find(client, auth_headers, available_asset.id, condition="Shiny")
    assert bad_condition.status_code == 422

    future = _find(
        client, auth_headers, available_asset.id, found_date=(date.today() + timedelta(days=1)).isoformat()
    )
    assert future.status_code == 422


@pytest.mark.integration
def test_lost_asset_cannot_be_repaired_or_assigned(
    client: TestClient, auth_headers: dict, available_asset: Asset, employee_a
):
    assert _lose(client, auth_headers, available_asset.id).status_code == 200

    repair = client.post(
        "/api/repairs",
        headers=auth_headers,
        json={
            "asset_id": available_asset.id,
            "repair_date": date.today().isoformat(),
            "problem": "Screen",
        },
    )
    assert repair.status_code == 400

    assign = client.post(
        "/api/assignments",
        headers=auth_headers,
        json={
            "asset_id": available_asset.id,
            "employee_id": employee_a.id,
            "assigned_date": date.today().isoformat(),
        },
    )
    assert assign.status_code == 400


@pytest.mark.integration
def test_dumping_a_lost_asset_clears_the_lost_details(
    client: TestClient, auth_headers: dict, available_asset: Asset, db: Session
):
    assert _lose(client, auth_headers, available_asset.id).status_code == 200

    response = client.post(
        "/api/dump",
        headers=auth_headers,
        json={
            "asset_id": available_asset.id,
            "dump_date": date.today().isoformat(),
            "reason": "Written off after loss",
        },
    )
    assert response.status_code == 200, response.text

    db.expire_all()
    asset = db.get(Asset, available_asset.id)
    assert asset.status == "DUMPED"
    assert asset.lost_at is None
    assert asset.lost_reason is None
    dumped = (
        db.query(AssetHistory)
        .filter(AssetHistory.asset_id == asset.id, AssetHistory.action == "DUMPED")
        .one()
    )
    assert dumped.metadata_json["was_lost"] is True


@pytest.mark.integration
def test_lost_and_found_need_assets_write_permission(
    client: TestClient, user_with_permissions, available_asset: Asset
):
    user = user_with_permissions(permissions={"assets": "read"})
    headers = _login_headers(client, user.email, "UserPass123!")

    assert _lose(client, headers, available_asset.id).status_code == 403
    assert _find(client, headers, available_asset.id).status_code == 403
