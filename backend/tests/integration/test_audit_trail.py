"""Audit trail (plan item 8): one permanent record per action, old -> new, who and why."""

from __future__ import annotations

from datetime import date, timedelta
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.models.asset import Asset
from app.models.audit_log import AuditLog
from app.models.employee import Employee
from app.models.vendor import Vendor
from tests.fixtures.users import _login_headers


def _rows(db: Session, **filters) -> list[AuditLog]:
    db.expire_all()
    query = db.query(AuditLog)
    for key, value in filters.items():
        query = query.filter(getattr(AuditLog, key) == value)
    return query.order_by(AuditLog.id).all()


def _change(row: AuditLog, entity: str, field: str) -> dict:
    return next(c for c in row.changes or [] if c["entity"] == entity and c["field"] == field)


@pytest.mark.integration
def test_assignment_writes_exactly_one_record_with_the_signed_in_actor(
    client: TestClient, auth_headers: dict, admin_user, available_asset: Asset, employee_a: Employee, db: Session
):
    before = len(_rows(db, asset_id=available_asset.id))
    response = client.post(
        "/api/assignments",
        headers=auth_headers,
        json={"asset_id": available_asset.id, "employee_id": employee_a.id, "assigned_date": date.today().isoformat()},
    )
    assert response.status_code == 201, response.text

    rows = _rows(db, asset_id=available_asset.id)
    assert len(rows) == before + 1
    row = rows[-1]
    assert row.action == "ASSIGNED"
    assert row.actor_user_id == admin_user.id
    assert row.actor_email == admin_user.email
    assert row.actor_name == admin_user.full_name
    assert row.source == "web"
    assert row.created_at.tzinfo is not None  # timestamptz, stored in UTC
    status = _change(row, "asset", "status")
    assert (status["old"], status["new"]) == ("AVAILABLE", "ASSIGNED")
    assignment = _change(row, "assignment", "employee_id")
    assert assignment["new"] == employee_a.id


@pytest.mark.integration
def test_sensitive_edit_needs_a_reason_and_records_old_and_new(
    client: TestClient, auth_headers: dict, available_asset: Asset, db: Session
):
    before = len(_rows(db, asset_id=available_asset.id))
    start = available_asset.condition
    assert start in ("New", "Refurbished", "Fair")
    refused = client.put(
        f"/api/assets/{available_asset.id}", headers=auth_headers, json={"condition": "Damaged"}
    )
    assert refused.status_code == 400
    assert "reason is required" in refused.json()["detail"]
    assert len(_rows(db, asset_id=available_asset.id)) == before
    db.expire_all()
    assert db.get(Asset, available_asset.id).condition == start

    saved = client.put(
        f"/api/assets/{available_asset.id}",
        headers=auth_headers,
        json={"condition": "Damaged", "change_reason": "Dropped during office move"},
    )
    assert saved.status_code == 200, saved.text
    row = _rows(db, asset_id=available_asset.id)[-1]
    assert row.action == "UPDATED"
    assert row.reason == "Dropped during office move"
    condition = _change(row, "asset", "condition")
    assert (condition["old"], condition["new"]) == (start, "Damaged")

    history = client.get(f"/api/assets/{available_asset.id}/history", headers=auth_headers)
    assert history.status_code == 200
    body = history.json()
    assert body["truncated"] is False
    newest = body["items"][0]
    assert newest["reason"] == "Dropped during office move"
    assert {"entity": "asset", "field": "condition", "old": start, "new": "Damaged"}.items() <= next(
        c for c in newest["changes"] if c["field"] == "condition"
    ).items()


@pytest.mark.integration
def test_cost_change_needs_reason_but_filling_an_empty_cost_does_not(
    client: TestClient, auth_headers: dict, available_asset: Asset, db: Session
):
    db.execute(text("UPDATE assets SET purchase_cost = NULL WHERE id = :id"), {"id": available_asset.id})
    db.commit()
    filled = client.put(f"/api/assets/{available_asset.id}", headers=auth_headers, json={"purchase_cost": "50000"})
    assert filled.status_code == 200, filled.text
    changed = client.put(f"/api/assets/{available_asset.id}", headers=auth_headers, json={"purchase_cost": "45000"})
    assert changed.status_code == 400
    assert "purchase cost" in changed.json()["detail"]


@pytest.mark.integration
def test_audit_rows_cannot_be_changed_or_deleted_in_the_database(db: Session, available_asset: Asset):
    row = _rows(db, asset_id=available_asset.id)[-1]
    with pytest.raises(DBAPIError, match="append-only"):
        db.execute(text("UPDATE audit_log SET reason = 'edited' WHERE id = :id"), {"id": row.id})
        db.flush()
    db.rollback()
    with pytest.raises(DBAPIError, match="append-only"):
        db.execute(text("DELETE FROM audit_log WHERE id = :id"), {"id": row.id})
        db.flush()
    db.rollback()


@pytest.mark.integration
def test_api_offers_no_way_to_change_a_record(client: TestClient, auth_headers: dict, available_asset: Asset, db: Session):
    row = _rows(db, asset_id=available_asset.id)[-1]
    for method in ("put", "patch", "delete"):
        response = getattr(client, method)(f"/api/audit-logs/{row.id}", headers=auth_headers)
        assert response.status_code in (404, 405)


@pytest.mark.integration
def test_vendor_edit_is_recorded_without_an_asset(
    client: TestClient, auth_headers: dict, vendor_a: Vendor, db: Session
):
    response = client.put(f"/api/vendors/{vendor_a.id}", headers=auth_headers, json={"phone": "9111111111"})
    assert response.status_code == 200, response.text
    row = _rows(db, entity_type="vendor", entity_id=vendor_a.id)[-1]
    assert row.action == "VENDOR_UPDATED"
    assert row.asset_id is None
    phone = _change(row, "vendor", "phone")
    assert (phone["old"], phone["new"]) == ("9000000001", "9111111111")


@pytest.mark.integration
def test_delete_needs_a_reason_and_the_record_outlives_the_asset(
    client: TestClient, auth_headers: dict, available_asset: Asset, db: Session
):
    asset_id = available_asset.id
    refused = client.delete(f"/api/assets/{asset_id}", headers=auth_headers)
    assert refused.status_code == 400
    deleted = client.delete(f"/api/assets/{asset_id}?reason=Duplicate%20entry", headers=auth_headers)
    assert deleted.status_code == 204, deleted.text
    db.expire_all()
    assert db.get(Asset, asset_id) is None
    row = _rows(db, asset_id=asset_id)[-1]
    assert row.action == "DELETED"
    assert row.reason == "Duplicate entry"
    assert _change(row, "asset", "asset_code")["old"] == available_asset.asset_code


@pytest.mark.integration
def test_found_needs_a_reason(client: TestClient, auth_headers: dict, available_asset: Asset):
    lost = client.post(
        "/api/lost",
        headers=auth_headers,
        json={"asset_id": available_asset.id, "lost_date": date.today().isoformat(), "reason": "Not in store"},
    )
    assert lost.status_code == 200, lost.text
    refused = client.post(
        "/api/found", headers=auth_headers, json={"asset_id": available_asset.id, "found_date": date.today().isoformat()}
    )
    assert refused.status_code == 400
    assert "reason is required" in refused.json()["detail"]


@pytest.mark.integration
def test_a_refused_action_writes_nothing(
    client: TestClient, auth_headers: dict, available_asset: Asset, db: Session
):
    before = db.query(AuditLog).count()
    response = client.post(
        "/api/returns", headers=auth_headers, json={"asset_id": available_asset.id, "return_date": "2025-06-01"}
    )
    assert response.status_code == 400
    db.rollback()
    assert db.query(AuditLog).count() == before


@pytest.mark.integration
def test_audit_log_filters_and_excel_export(
    client: TestClient, auth_headers: dict, available_asset: Asset, employee_a: Employee
):
    client.post(
        "/api/assignments",
        headers=auth_headers,
        json={"asset_id": available_asset.id, "employee_id": employee_a.id, "assigned_date": date.today().isoformat()},
    )
    page = client.get(
        f"/api/audit-logs?asset_code={available_asset.asset_code}&action=ASSIGNED", headers=auth_headers
    )
    assert page.status_code == 200, page.text
    body = page.json()
    assert body["total"] == 1
    assert body["items"][0]["asset_code"] == available_asset.asset_code

    future = (date.today() + timedelta(days=2)).isoformat()
    empty = client.get(f"/api/audit-logs?date_from={future}", headers=auth_headers)
    assert empty.json()["total"] == 0

    export = client.get(f"/api/audit-logs/export?asset_id={available_asset.id}", headers=auth_headers)
    assert export.status_code == 200
    sheet = load_workbook(BytesIO(export.content)).active
    assert sheet.cell(row=1, column=1).value == "Time (IST)"
    actions = {sheet.cell(row=r, column=2).value for r in range(2, sheet.max_row + 1)}
    assert "ASSIGNED" in actions


@pytest.mark.integration
def test_audit_log_needs_audit_read_access(client: TestClient, user_with_permissions):
    user_with_permissions(email="clerk@test.com", permissions={"assets": "write"})
    clerk = _login_headers(client, "clerk@test.com", "UserPass123!")
    assert client.get("/api/audit-logs", headers=clerk).status_code == 403

    user_with_permissions(email="auditor@test.com", permissions={"audit": "write"})
    auditor = _login_headers(client, "auditor@test.com", "UserPass123!")
    assert client.get("/api/audit-logs", headers=auditor).status_code == 200


@pytest.mark.unit
def test_audit_module_is_never_granted_write():
    from app.core.access import normalize_permissions

    assert normalize_permissions({"audit": "write"}) == {"audit": "read"}
