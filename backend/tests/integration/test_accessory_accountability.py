"""Accessory checklist from assignment through return, transfer, loss, disposal, and repair."""

from __future__ import annotations

from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.asset import Asset, AssetAssignment, AssetHistory, AssetReturn
from app.models.employee import Employee


def _assign(client, headers, asset_id, employee_id, accessories):
    body = {
        "asset_id": asset_id,
        "employee_id": employee_id,
        "assigned_date": "2026-01-10",
    }
    if accessories is not None:
        body["accessories"] = accessories
    return client.post("/api/assignments", headers=headers, json=body)


@pytest.mark.integration
def test_issue_return_and_history_keep_the_checklist(
    client: TestClient, auth_headers: dict, available_asset: Asset, employee_a: Employee, db: Session
):
    assigned = _assign(
        client,
        auth_headers,
        available_asset.id,
        employee_a.id,
        {"Charger": True, "bag": False, "mouse": True},
    )
    assert assigned.status_code == 201, assigned.text
    assert assigned.json()["accessories"] == {"charger": True, "bag": False, "mouse": True}

    listed = client.get("/api/assets?status=ASSIGNED", headers=auth_headers).json()
    row = next(item for item in listed if item["id"] == available_asset.id)
    assert row["issued_accessories"] == {"charger": True, "bag": False, "mouse": True}

    returned = client.post(
        "/api/returns",
        headers=auth_headers,
        json={
            "asset_id": available_asset.id,
            "return_date": "2026-02-01",
            "accessories": {"charger": True, "bag": True, "mouse": False},
        },
    )
    assert returned.status_code == 201, returned.text
    assert returned.json()["missing_accessories"] == ["mouse"]
    assert returned.json()["unexpected_accessories"] == ["bag"]

    db.expire_all()
    history = (
        db.query(AssetHistory)
        .filter(AssetHistory.asset_id == available_asset.id, AssetHistory.action == "RETURNED")
        .one()
    )
    assert history.metadata_json["missing_accessories"] == ["mouse"]
    assert history.metadata_json["unexpected_accessories"] == ["bag"]
    assert history.metadata_json["issued_accessories"]["charger"] is True
    closed = db.query(AssetAssignment).filter(AssetAssignment.asset_id == available_asset.id).one()
    assert closed.accessories["charger"] is True
    assert closed.returned_date == date(2026, 2, 1)


@pytest.mark.integration
def test_omitted_checklist_is_not_invented_and_unknown_names_are_rejected(
    client: TestClient, auth_headers: dict, available_asset: Asset, employee_a: Employee, db: Session
):
    assigned = _assign(client, auth_headers, available_asset.id, employee_a.id, None)
    assert assigned.status_code == 201, assigned.text
    assert assigned.json()["accessories"] is None

    unknown = client.post(
        "/api/assignments",
        headers=auth_headers,
        json={
            "asset_id": available_asset.id,
            "employee_id": employee_a.id,
            "assigned_date": "2026-02-03",
            "accessories": {"keyboard": True},
        },
    )
    assert unknown.status_code == 422

    returned = client.post(
        "/api/returns",
        headers=auth_headers,
        json={"asset_id": available_asset.id, "return_date": "2026-02-02"},
    )
    assert returned.status_code == 201, returned.text
    assert returned.json()["accessories"] is None
    assert returned.json()["missing_accessories"] == []


@pytest.mark.integration
def test_explicit_empty_checklist_can_be_returned_as_empty(
    client: TestClient, auth_headers: dict, available_asset: Asset, employee_a: Employee
):
    assigned = _assign(client, auth_headers, available_asset.id, employee_a.id, {})
    assert assigned.status_code == 201, assigned.text
    assert assigned.json()["accessories"] == {}
    missing = client.post(
        "/api/returns",
        headers=auth_headers,
        json={"asset_id": available_asset.id, "return_date": "2026-02-04"},
    )
    assert missing.status_code == 400
    answered = client.post(
        "/api/returns",
        headers=auth_headers,
        json={
            "asset_id": available_asset.id,
            "return_date": "2026-02-04",
            "accessories": {"charger": False, "bag": False, "mouse": False},
        },
    )
    assert answered.status_code == 201, answered.text
    assert answered.json()["missing_accessories"] == []


@pytest.mark.integration
def test_reassign_keeps_the_old_checklist_and_copies_it(
    client: TestClient,
    auth_headers: dict,
    available_asset: Asset,
    employee_a: Employee,
    employee_b: Employee,
    db: Session,
):
    assert _assign(
        client, auth_headers, available_asset.id, employee_a.id, {"charger": True, "bag": True, "mouse": False}
    ).status_code == 201
    moved = client.post(
        "/api/reassign",
        headers=auth_headers,
        json={
            "asset_id": available_asset.id,
            "new_employee_id": employee_b.id,
            "reassignment_date": "2026-03-01",
            "reason": "Team change",
        },
    )
    assert moved.status_code == 201, moved.text
    assert moved.json()["accessories"] == {"charger": True, "bag": True, "mouse": False}
    assert moved.json()["employee_id"] == employee_b.id
    db.expire_all()
    rows = (
        db.query(AssetAssignment)
        .filter(AssetAssignment.asset_id == available_asset.id)
        .order_by(AssetAssignment.id)
        .all()
    )
    assert rows[0].employee_id == employee_a.id
    assert rows[0].returned_date == date(2026, 3, 1)
    assert rows[0].accessories["bag"] is True
    assert rows[1].employee_id == employee_b.id
    assert rows[1].returned_date is None
    assert db.query(AssetReturn).filter(AssetReturn.asset_id == available_asset.id).count() == 0
    history = (
        db.query(AssetHistory)
        .filter(AssetHistory.asset_id == available_asset.id, AssetHistory.action == "REASSIGNED")
        .one()
    )
    assert history.metadata_json["accessory_outcome"] == "transferred"


@pytest.mark.integration
def test_lost_and_dump_do_not_pretend_accessories_were_returned(
    client: TestClient, auth_headers: dict, available_asset: Asset, employee_a: Employee, db: Session
):
    assert _assign(client, auth_headers, available_asset.id, employee_a.id, {"charger": True}).status_code == 201
    lost = client.post(
        "/api/lost",
        headers=auth_headers,
        json={"asset_id": available_asset.id, "lost_date": "2026-04-01", "reason": "Not on the desk"},
    )
    assert lost.status_code == 200, lost.text
    db.expire_all()
    entry = (
        db.query(AssetHistory)
        .filter(AssetHistory.asset_id == available_asset.id, AssetHistory.action == "LOST")
        .one()
    )
    assert entry.metadata_json["accessory_outcome"] == "not_inspected"
    assert entry.metadata_json["issued_accessories"]["charger"] is True
    assert db.query(AssetReturn).filter(AssetReturn.asset_id == available_asset.id).count() == 0

    found = client.post(
        "/api/found",
        headers=auth_headers,
        json={"asset_id": available_asset.id, "found_date": "2026-04-02", "reason": "Found in store"},
    )
    assert found.status_code == 200, found.text
    second = client.post(
        "/api/assignments",
        headers=auth_headers,
        json={
            "asset_id": available_asset.id,
            "employee_id": employee_a.id,
            "assigned_date": "2026-04-02",
            "accessories": {"bag": True},
        },
    )
    assert second.status_code == 201, second.text
    dumped = client.post(
        "/api/dump",
        headers=auth_headers,
        json={"asset_id": available_asset.id, "dump_date": "2026-04-03", "reason": "Broken"},
    )
    assert dumped.status_code == 200, dumped.text
    db.expire_all()
    dump_entry = (
        db.query(AssetHistory)
        .filter(AssetHistory.asset_id == available_asset.id, AssetHistory.action == "DUMPED")
        .one()
    )
    assert dump_entry.metadata_json["accessory_outcome"] == "not_inspected"
    assert db.query(AssetReturn).filter(AssetReturn.asset_id == available_asset.id).count() == 0


@pytest.mark.integration
def test_repair_without_restore_requires_the_issued_checklist(
    client: TestClient, auth_headers: dict, available_asset: Asset, employee_a: Employee, db: Session
):
    assert _assign(client, auth_headers, available_asset.id, employee_a.id, {"charger": True, "mouse": True}).status_code == 201
    started = client.post(
        "/api/repairs",
        headers=auth_headers,
        json={"asset_id": available_asset.id, "repair_date": "2026-05-01", "problem": "No power"},
    )
    assert started.status_code == 201, started.text
    repair_id = started.json()["id"]
    assert started.json()["issued_accessories"]["charger"] is True

    blocked = client.post(
        f"/api/repairs/{repair_id}/complete",
        headers=auth_headers,
        json={"returned_date": "2026-05-10", "restore_to_employee": False},
    )
    assert blocked.status_code == 400

    done = client.post(
        f"/api/repairs/{repair_id}/complete",
        headers=auth_headers,
        json={
            "returned_date": "2026-05-10",
            "restore_to_employee": False,
            "accessories": {"charger": False, "mouse": True},
        },
    )
    assert done.status_code == 200, done.text
    db.expire_all()
    ret = db.query(AssetReturn).filter(AssetReturn.asset_id == available_asset.id).one()
    assert ret.accessories["charger"] is False
    history = (
        db.query(AssetHistory)
        .filter(AssetHistory.asset_id == available_asset.id, AssetHistory.action == "RETURNED")
        .one()
    )
    assert history.metadata_json["missing_accessories"] == ["charger"]


@pytest.mark.integration
def test_second_return_does_not_close_the_assignment_again(
    client: TestClient, auth_headers: dict, available_asset: Asset, employee_a: Employee
):
    assert _assign(client, auth_headers, available_asset.id, employee_a.id, {"bag": True}).status_code == 201
    first = client.post(
        "/api/returns",
        headers=auth_headers,
        json={"asset_id": available_asset.id, "return_date": "2026-06-01", "accessories": {"bag": True}},
    )
    assert first.status_code == 201, first.text
    second = client.post(
        "/api/returns",
        headers=auth_headers,
        json={"asset_id": available_asset.id, "return_date": "2026-06-02", "accessories": {"bag": True}},
    )
    assert second.status_code == 400
    assert "No active assignment" in second.json()["detail"]
