"""API integration tests for employees."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.asset import Asset, AssetAssignment, AssetHistory, AssetReturn
from app.models.employee import Employee
from app.services.history import append_history


@pytest.mark.integration
def test_create_and_list_employee(client: TestClient, auth_headers: dict):
    created = client.post(
        "/api/employees",
        headers=auth_headers,
        json={
            "employee_code": "EMP100",
            "name": "Carol White",
            "email": "carol@company.com",
            "department": "Finance",
            "designation": "Analyst",
            "location": "Mumbai",
            "joining_date": "2024-03-01",
            "status": "Active",
        },
    )
    assert created.status_code == 201, created.text
    assert created.json()["employee_code"] == "EMP100"

    listed = client.get("/api/employees", headers=auth_headers)
    assert listed.status_code == 200
    assert any(e["email"] == "carol@company.com" for e in listed.json())


@pytest.mark.integration
def test_create_employee_requires_code(client: TestClient, auth_headers: dict):
    response = client.post(
        "/api/employees",
        headers=auth_headers,
        json={
            "name": "No Code",
            "email": "nocode@company.com",
            "department": "IT",
            "designation": "Eng",
            "location": "Pune",
        },
    )
    assert response.status_code == 422


@pytest.mark.integration
def test_duplicate_employee_email_rejected(
    client: TestClient, auth_headers: dict, employee_a: Employee
):
    response = client.post(
        "/api/employees",
        headers=auth_headers,
        json={
            "employee_code": "EMPCLONE",
            "name": "Clone",
            "email": employee_a.email,
            "department": "IT",
            "designation": "Eng",
            "location": "Pune",
        },
    )
    assert response.status_code == 400
    assert "Email already exists" in response.json()["detail"]


@pytest.mark.integration
def test_get_and_update_employee(
    client: TestClient, auth_headers: dict, employee_a: Employee
):
    detail = client.get(f"/api/employees/{employee_a.id}", headers=auth_headers)
    assert detail.status_code == 200
    assert detail.json()["employee_code"] == "EMP001"

    updated = client.put(
        f"/api/employees/{employee_a.id}",
        headers=auth_headers,
        json={"department": "Platform", "status": "Active"},
    )
    assert updated.status_code == 200
    assert updated.json()["department"] == "Platform"


@pytest.mark.integration
def test_get_nonexistent_employee(client: TestClient, auth_headers: dict):
    response = client.get("/api/employees/99999", headers=auth_headers)
    assert response.status_code == 404


@pytest.mark.integration
def test_cannot_set_inactive_when_assigned(
    client: TestClient, auth_headers: dict, employee_a: Employee, assigned_asset
):
    response = client.put(
        f"/api/employees/{employee_a.id}",
        headers=auth_headers,
        json={"status": "Inactive"},
    )
    assert response.status_code == 400
    assert "assigned assets" in response.json()["detail"]
    listed = client.get("/api/employees", headers=auth_headers)
    match = next(e for e in listed.json() if e["id"] == employee_a.id)
    assert match["status"] == "Active"


@pytest.mark.integration
def test_can_update_other_fields_when_assigned(
    client: TestClient, auth_headers: dict, employee_a: Employee, assigned_asset
):
    response = client.put(
        f"/api/employees/{employee_a.id}",
        headers=auth_headers,
        json={"department": "Platform", "status": "Active"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["department"] == "Platform"
    assert response.json()["status"] == "Active"


@pytest.mark.integration
def test_can_set_inactive_when_unassigned(
    client: TestClient, auth_headers: dict, employee_b: Employee, db: Session
):
    response = client.put(
        f"/api/employees/{employee_b.id}",
        headers=auth_headers,
        json={"status": "Inactive"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "Inactive"
    from app.models.audit import AuditEvent

    db.expire_all()
    event = db.query(AuditEvent).filter(AuditEvent.action == "EMPLOYEE_STATUS_CHANGED").one()
    assert event.details["from"] == "Active"
    assert event.details["to"] == "Inactive"
    assert event.target == employee_b.email


@pytest.mark.integration
def test_delete_employee(client: TestClient, auth_headers: dict, inactive_employee: Employee):
    response = client.delete(f"/api/employees/{inactive_employee.id}", headers=auth_headers)
    assert response.status_code == 204
    listed = client.get("/api/employees", headers=auth_headers)
    assert all(e["id"] != inactive_employee.id for e in listed.json())


@pytest.mark.integration
def test_delete_employee_blocked_when_active(
    client: TestClient, auth_headers: dict, employee_b: Employee
):
    response = client.delete(f"/api/employees/{employee_b.id}", headers=auth_headers)
    assert response.status_code == 400
    assert "Inactive" in response.json()["detail"]


@pytest.mark.integration
def test_delete_employee_blocked_when_assigned(
    client: TestClient, auth_headers: dict, employee_a: Employee, assigned_asset
):
    response = client.delete(f"/api/employees/{employee_a.id}", headers=auth_headers)
    assert response.status_code == 400
    assert "Return all assigned assets" in response.json()["detail"]


@pytest.mark.integration
def test_delete_employee_blocked_when_assigned_even_if_inactive(
    client: TestClient, auth_headers: dict, db: Session, employee_a: Employee, assigned_asset
):
    employee_a.status = "Inactive"
    db.commit()
    response = client.delete(f"/api/employees/{employee_a.id}", headers=auth_headers)
    assert response.status_code == 400
    assert "Return all assigned assets" in response.json()["detail"]


@pytest.mark.integration
def test_employee_with_asset_history_leaves_the_register_and_keeps_history(
    client: TestClient,
    auth_headers: dict,
    db: Session,
    employee_b: Employee,
    available_asset: Asset,
):
    append_history(
        db,
        asset_id=available_asset.id,
        action="ASSIGNED",
        description=f"Assigned to {employee_b.name} ({employee_b.employee_code})",
        performed_by="Admin User",
        to_employee_id=employee_b.id,
    )
    employee_b.status = "Inactive"
    db.commit()

    response = client.delete(f"/api/employees/{employee_b.id}", headers=auth_headers)
    assert response.status_code == 204

    listed = client.get("/api/employees", headers=auth_headers)
    assert all(e["id"] != employee_b.id for e in listed.json())
    assert client.get(f"/api/employees/{employee_b.id}", headers=auth_headers).status_code == 404

    db.expire_all()
    kept = db.get(Employee, employee_b.id)
    assert kept is not None
    assert kept.removed_at is not None
    rows = db.query(AssetHistory).filter(AssetHistory.asset_id == available_asset.id).all()
    assert any(row.to_employee_id == employee_b.id for row in rows)


@pytest.mark.integration
def test_employee_who_held_an_asset_keeps_assignment_records(
    client: TestClient, auth_headers: dict, db: Session, employee_a: Employee, available_asset: Asset
):
    assigned = client.post(
        "/api/assignments",
        headers=auth_headers,
        json={"asset_id": available_asset.id, "employee_id": employee_a.id, "assigned_date": "2025-07-01"},
    )
    assert assigned.status_code == 201, assigned.text
    returned = client.post(
        "/api/returns",
        headers=auth_headers,
        json={"asset_id": available_asset.id, "return_date": "2025-07-10"},
    )
    assert returned.status_code == 201, returned.text
    employee_a.status = "Inactive"
    db.commit()

    response = client.delete(f"/api/employees/{employee_a.id}", headers=auth_headers)
    assert response.status_code == 204
    listed = client.get("/api/employees", headers=auth_headers)
    assert all(e["id"] != employee_a.id for e in listed.json())
    db.expire_all()
    kept = db.get(Employee, employee_a.id)
    assert kept is not None
    assert kept.removed_at is not None
    assert db.query(AssetAssignment).filter(AssetAssignment.employee_id == employee_a.id).count() == 1
    assert db.query(AssetReturn).filter(AssetReturn.employee_id == employee_a.id).count() == 1


@pytest.mark.integration
def test_employees_require_auth(client: TestClient):
    assert client.get("/api/employees").status_code == 401


@pytest.mark.integration
def test_employee_work_device_is_saved_and_listed(client: TestClient, auth_headers: dict):
    created = client.post(
        "/api/employees",
        headers=auth_headers,
        json={
            "employee_code": "EMP710",
            "name": "Personal User",
            "email": "personal.user@company.com",
            "department": "Operations",
            "designation": "Executive",
            "location": "Mahape-Onsite",
            "work_device": "personal",
        },
    )
    assert created.status_code == 201, created.text
    assert created.json()["work_device"] == "PERSONAL"

    listed = client.get("/api/employees", headers=auth_headers)
    match = next(e for e in listed.json() if e["employee_code"] == "EMP710")
    assert match["work_device"] == "PERSONAL"

    updated = client.put(
        f"/api/employees/{created.json()['id']}",
        headers=auth_headers,
        json={"work_device": "CLIENT"},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["work_device"] == "CLIENT"

    detail = client.get(f"/api/employees/{created.json()['id']}", headers=auth_headers)
    assert detail.status_code == 200
    assert detail.json()["work_device"] == "CLIENT"

    bad = client.post(
        "/api/employees",
        headers=auth_headers,
        json={
            "employee_code": "EMP711",
            "name": "Bad Device",
            "email": "bad.device@company.com",
            "department": "Operations",
            "designation": "Executive",
            "location": "Pune",
            "work_device": "OWNED",
        },
    )
    assert bad.status_code == 422


def _employee(code: str, email: str, department: str, location: str, status: str = "Active") -> dict:
    return {
        "employee_code": code,
        "name": f"Person {code}",
        "email": email,
        "department": department,
        "designation": "Engineer",
        "location": location,
        "status": status,
    }


@pytest.mark.integration
def test_department_and_location_reuse_the_existing_spelling(client: TestClient, auth_headers: dict):
    first = client.post("/api/employees", headers=auth_headers, json=_employee("EMP501", "a@c.com", "Technical", "Pune Office"))
    assert first.status_code == 201, first.text
    second = client.post(
        "/api/employees", headers=auth_headers, json=_employee("EMP502", "b@c.com", "  TECHNICAL ", "pune   office")
    )
    assert second.status_code == 201, second.text
    assert second.json()["department"] == "Technical"
    assert second.json()["location"] == "Pune Office"

    updated = client.put(
        f"/api/employees/{second.json()['id']}", headers=auth_headers, json={"department": "technical"}
    )
    assert updated.json()["department"] == "Technical"


@pytest.mark.integration
def test_retired_location_names_are_saved_as_the_remaining_site(client: TestClient, auth_headers: dict):
    mahape = client.post(
        "/api/employees", headers=auth_headers, json=_employee("EMP801", "mahape@c.com", "IT", "Mahape")
    )
    assert mahape.status_code == 201, mahape.text
    assert mahape.json()["location"] == "Mahape-Onsite"

    techberry = client.post(
        "/api/employees", headers=auth_headers, json=_employee("EMP802", "tb@c.com", "IT", "TECHBERRY")
    )
    assert techberry.status_code == 201, techberry.text
    assert techberry.json()["location"] == "Techberry OFFICE"

    infotech = client.post(
        "/api/employees",
        headers=auth_headers,
        json=_employee("EMP803", "infotech@c.com", "IT", "Techberry Infotech"),
    )
    assert infotech.status_code == 201, infotech.text
    assert infotech.json()["location"] == "Techberry OFFICE"

    client_site = client.post(
        "/api/employees",
        headers=auth_headers,
        json=_employee("EMP804", "client@c.com", "IT", "Techberry OFFICE/CLIENT"),
    )
    assert client_site.status_code == 201, client_site.text
    assert client_site.json()["location"] == "Techberry OFFICE/CLIENT"

    updated = client.put(
        f"/api/employees/{mahape.json()['id']}",
        headers=auth_headers,
        json={"location": "Techberry Infotech"},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["location"] == "Techberry OFFICE"


@pytest.mark.integration
def test_status_is_active_or_inactive_only(client: TestClient, auth_headers: dict):
    lower = client.post(
        "/api/employees", headers=auth_headers, json=_employee("EMP601", "c@c.com", "HR", "Pune", status="active")
    )
    assert lower.status_code == 201, lower.text
    assert lower.json()["status"] == "Active"

    bad = client.post(
        "/api/employees", headers=auth_headers, json=_employee("EMP602", "d@c.com", "HR", "Pune", status="Left")
    )
    assert bad.status_code == 422
    assert "Active or Inactive" in bad.text

    vendor = client.post("/api/vendors", headers=auth_headers, json={"name": "Acme", "status": "Retired"})
    assert vendor.status_code == 422
