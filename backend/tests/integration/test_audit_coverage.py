"""Audit records for the operations Task 8 must capture.

These tests read the audit row itself: action, actor, source, reason, and old/new
values. An HTTP success code is not treated as proof that the trail was written.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy.orm import Session

from app.core.actor import acting_as
from app.models.asset import Asset
from app.models.audit import AuditEvent
from app.models.audit_log import AuditLog
from app.models.email import EmailOutbox
from app.models.employee import Employee
from app.models.user import User
from app.models.vendor import Vendor
from app.services import notifications, software as software_service
from app.services.mail import MailError
from app.services.notifications import SmtpConfig
from tests.fixtures.software import subscription_payload
from tests.fixtures.users import _login_headers

TODAY = date.today().isoformat()
READY = SmtpConfig(
    host="smtp.test",
    port=587,
    use_tls=True,
    username="mailer@testco.com",
    password="not-used",
    from_address="mailer@testco.com",
)


def _rows(db: Session, action: str, **filters) -> list[AuditLog]:
    db.expire_all()
    query = db.query(AuditLog).filter(AuditLog.action == action)
    for key, value in filters.items():
        query = query.filter(getattr(AuditLog, key) == value)
    return query.order_by(AuditLog.id).all()


def _one(db: Session, action: str, **filters) -> AuditLog:
    rows = _rows(db, action, **filters)
    assert len(rows) == 1, [row.action for row in db.query(AuditLog).order_by(AuditLog.id)]
    return rows[0]


def _change(row: AuditLog, field: str, entity: str | None = None) -> dict:
    matches = [change for change in (row.changes or []) if change["field"] == field and (entity is None or change["entity"] == entity)]
    assert matches, row.changes
    return matches[-1]


def _web_actor(row: AuditLog, user: User) -> None:
    assert row.actor_user_id == user.id
    assert row.actor_name == user.full_name
    assert row.actor_email == user.email
    assert row.source == "web"
    assert row.created_at is not None


@pytest.mark.integration
def test_creating_an_asset_is_one_audit_record_with_the_signed_in_actor(
    client: TestClient, auth_headers: dict, admin_user: User, asset_type_laptop, vendor_a: Vendor, db: Session
):
    response = client.post(
        "/api/assets",
        headers=auth_headers,
        json={
            "asset_type_id": asset_type_laptop.id,
            "vendor_id": vendor_a.id,
            "brand": "Dell",
            "model": "Latitude 5550",
            "serial_number": "SN-AUDIT-CREATE",
            "purchase_date": "2025-01-10",
            "purchase_cost": "65000.00",
            "received_date": "2025-01-12",
            "location": "Mumbai",
            "condition": "New",
            "specifications": {"processor": "Intel i7", "ram": "32 GB", "storage": "1 TB"},
        },
    )
    assert response.status_code == 201, response.text
    asset_id = response.json()["id"]
    rows = db.query(AuditLog).filter(AuditLog.asset_id == asset_id).all()
    assert len(rows) == 1
    row = rows[0]
    assert row.action == "PURCHASED"
    assert row.entity_type == "asset" and row.entity_id == asset_id
    assert "RECEIVED" in row.details["actions"]
    assert _change(row, "ram", "specification")["new"] == "32 GB"
    assert _change(row, "brand", "asset")["new"] == "Dell"
    _web_actor(row, admin_user)


@pytest.mark.integration
def test_one_asset_edit_is_one_audit_record_with_old_and_new_values(
    client: TestClient, auth_headers: dict, admin_user: User, available_asset: Asset, db: Session
):
    before = db.query(AuditLog).filter(AuditLog.asset_id == available_asset.id).count()
    response = client.put(
        f"/api/assets/{available_asset.id}",
        headers=auth_headers,
        json={"notes": "Shelf B", "specifications": {"ram": "32 GB"}},
    )
    assert response.status_code == 200, response.text
    rows = db.query(AuditLog).filter(AuditLog.asset_id == available_asset.id).order_by(AuditLog.id).all()
    assert len(rows) == before + 1
    row = rows[-1]
    assert row.action == "UPDATED"
    assert _change(row, "notes", "asset") == {
        "entity": "asset",
        "id": available_asset.id,
        "field": "notes",
        "old": None,
        "new": "Shelf B",
    }
    assert _change(row, "ram", "specification")["old"] == "16 GB"
    assert _change(row, "ram", "specification")["new"] == "32 GB"
    _web_actor(row, admin_user)


@pytest.mark.integration
@pytest.mark.parametrize(
    "payload",
    [
        {"purchase_cost": "1.00"},
        {"purchase_date": "2024-06-01"},
        {"condition": "Damaged"},
    ],
)
def test_a_sensitive_change_without_a_reason_writes_no_audit_record(
    client: TestClient, auth_headers: dict, available_asset: Asset, db: Session, payload: dict
):
    before = db.query(AuditLog).count()
    response = client.put(f"/api/assets/{available_asset.id}", headers=auth_headers, json=payload)
    assert response.status_code == 400, response.text
    db.rollback()
    assert db.query(AuditLog).count() == before
    assert db.get(Asset, available_asset.id).purchase_cost == available_asset.purchase_cost


@pytest.mark.integration
def test_a_warranty_change_keeps_its_reason(
    client: TestClient, auth_headers: dict, available_asset: Asset, db: Session
):
    filled = client.put(
        f"/api/assets/{available_asset.id}",
        headers=auth_headers,
        json={"warranty_months": 12},
    )
    assert filled.status_code == 200, filled.text
    before = db.query(AuditLog).count()
    refused = client.put(
        f"/api/assets/{available_asset.id}",
        headers=auth_headers,
        json={"warranty_months": 24},
    )
    assert refused.status_code == 400, refused.text
    db.rollback()
    assert db.query(AuditLog).count() == before
    accepted = client.put(
        f"/api/assets/{available_asset.id}",
        headers=auth_headers,
        json={"warranty_months": 24, "change_reason": "Vendor extended the warranty"},
    )
    assert accepted.status_code == 200, accepted.text
    # The fill-in and the accepted change are both UPDATED; the latest one carries the reason.
    latest = _rows(db, "UPDATED", asset_id=available_asset.id)[-1]
    assert latest.reason == "Vendor extended the warranty"
    assert _change(latest, "warranty_months")["old"] == 12
    assert _change(latest, "warranty_months")["new"] == 24


@pytest.mark.integration
def test_deleting_an_unused_asset_requires_a_reason_and_keeps_the_removed_specification(
    client: TestClient, auth_headers: dict, admin_user: User, available_asset: Asset, db: Session
):
    before = db.query(AuditLog).count()
    refused = client.delete(f"/api/assets/{available_asset.id}", headers=auth_headers)
    assert refused.status_code == 400
    db.rollback()
    assert db.query(AuditLog).count() == before
    assert db.get(Asset, available_asset.id) is not None

    deleted = client.delete(
        f"/api/assets/{available_asset.id}",
        headers=auth_headers,
        params={"reason": "Added by mistake"},
    )
    assert deleted.status_code == 204, deleted.text
    row = _one(db, "DELETED", asset_id=available_asset.id)
    assert row.reason == "Added by mistake"
    assert row.summary.startswith(f"Deleted {available_asset.asset_code}")
    removed = _change(row, "ram", "specification")
    assert removed["old"] == "16 GB" and removed["new"] is None
    _web_actor(row, admin_user)
    assert db.get(Asset, available_asset.id) is None


@pytest.mark.integration
def test_assignment_reassignment_return_repair_and_disposal_are_audited(
    client: TestClient,
    auth_headers: dict,
    admin_user: User,
    available_asset: Asset,
    employee_a: Employee,
    employee_b: Employee,
    db: Session,
):
    assigned = client.post(
        "/api/assignments",
        headers=auth_headers,
        json={"asset_id": available_asset.id, "employee_id": employee_a.id, "assigned_date": TODAY},
    )
    assert assigned.status_code == 201, assigned.text
    assign_row = _one(db, "ASSIGNED", asset_id=available_asset.id)
    assert employee_a.name in (assign_row.summary or "")
    _web_actor(assign_row, admin_user)

    moved = client.post(
        "/api/reassign",
        headers=auth_headers,
        json={
            "asset_id": available_asset.id,
            "new_employee_id": employee_b.id,
            "reassignment_date": TODAY,
            "reason": "Team change",
        },
    )
    assert moved.status_code == 201, moved.text
    move_row = _one(db, "REASSIGNED", asset_id=available_asset.id)
    assert move_row.reason == "Team change"
    assert move_row.details["reason"] == "Team change"
    assert "Team change" in (move_row.summary or "")
    assert employee_b.name in (move_row.summary or "")

    returned = client.post(
        "/api/returns",
        headers=auth_headers,
        json={"asset_id": available_asset.id, "return_date": TODAY, "condition": "Refurbished"},
    )
    assert returned.status_code == 201, returned.text
    assert _one(db, "RETURNED", asset_id=available_asset.id).actor_email == admin_user.email

    repair = client.post(
        "/api/repairs",
        headers=auth_headers,
        json={"asset_id": available_asset.id, "repair_date": TODAY, "problem": "Fan noise"},
    )
    assert repair.status_code == 201, repair.text
    repair_row = _one(db, "SENT_FOR_REPAIR", asset_id=available_asset.id)
    assert "Fan noise" in (repair_row.summary or "")
    completed = client.post(
        f"/api/repairs/{repair.json()['id']}/complete",
        headers=auth_headers,
        json={"returned_date": TODAY},
    )
    assert completed.status_code == 200, completed.text

    dumped = client.post(
        "/api/dump",
        headers=auth_headers,
        json={"asset_id": available_asset.id, "dump_date": TODAY, "reason": "Beyond repair"},
    )
    assert dumped.status_code == 200, dumped.text
    dump_row = _one(db, "DUMPED", asset_id=available_asset.id)
    assert dump_row.reason == "Beyond repair"
    _web_actor(dump_row, admin_user)


@pytest.mark.integration
def test_lost_and_found_keep_their_reasons_and_a_refused_found_writes_nothing(
    client: TestClient, auth_headers: dict, available_asset: Asset, db: Session
):
    missing_reason = client.post(
        "/api/lost",
        headers=auth_headers,
        json={"asset_id": available_asset.id, "lost_date": TODAY, "reason": " "},
    )
    assert missing_reason.status_code == 422
    lost = client.post(
        "/api/lost",
        headers=auth_headers,
        json={"asset_id": available_asset.id, "lost_date": TODAY, "reason": "Not at the desk"},
    )
    assert lost.status_code == 200, lost.text
    assert _one(db, "LOST", asset_id=available_asset.id).reason == "Not at the desk"

    before = db.query(AuditLog).count()
    refused = client.post(
        "/api/found",
        headers=auth_headers,
        json={"asset_id": available_asset.id, "found_date": TODAY},
    )
    assert refused.status_code == 400, refused.text
    db.rollback()
    assert db.query(AuditLog).count() == before
    assert db.get(Asset, available_asset.id).status == "LOST"

    found = client.post(
        "/api/found",
        headers=auth_headers,
        json={"asset_id": available_asset.id, "found_date": TODAY, "reason": "Found in the storeroom"},
    )
    assert found.status_code == 200, found.text
    assert _one(db, "FOUND", asset_id=available_asset.id).reason == "Found in the storeroom"


@pytest.mark.integration
def test_vendor_employee_and_software_changes_record_old_and_new_values(
    client: TestClient,
    auth_headers: dict,
    admin_user: User,
    vendor_a: Vendor,
    employee_a: Employee,
    software_product,
    db: Session,
):
    vendor = client.put(f"/api/vendors/{vendor_a.id}", headers=auth_headers, json={"phone": "9000000099"})
    assert vendor.status_code == 200, vendor.text
    vendor_row = _one(db, "VENDOR_UPDATED", entity_id=vendor_a.id)
    assert vendor_row.entity_type == "vendor"
    assert _change(vendor_row, "phone")["old"] == "9000000001"
    assert _change(vendor_row, "phone")["new"] == "9000000099"
    _web_actor(vendor_row, admin_user)

    employee = client.put(
        f"/api/employees/{employee_a.id}",
        headers=auth_headers,
        json={"designation": "Senior Engineer"},
    )
    assert employee.status_code == 200, employee.text
    employee_row = _one(db, "EMPLOYEE_UPDATED", entity_id=employee_a.id)
    assert _change(employee_row, "designation")["old"] == "Software Engineer"
    assert _change(employee_row, "designation")["new"] == "Senior Engineer"

    product = client.put(
        f"/api/software/products/{software_product.id}",
        headers=auth_headers,
        json={"name": "Figma Pro"},
    )
    assert product.status_code == 200, product.text
    product_row = _one(db, "UPDATED", entity_type="software", entity_id=software_product.id)
    assert _change(product_row, "name")["old"] == "Figma"
    assert _change(product_row, "name")["new"] == "Figma Pro"
    _web_actor(product_row, admin_user)


@pytest.mark.integration
def test_usage_entries_record_the_amount_change(
    client: TestClient, auth_headers: dict, admin_user: User, software_product, db: Session
):
    plan = software_service.create_subscription(
        db,
        software_product.id,
        subscription_payload(plan_name="Metered", license_model="CONSUMPTION", billing_cycle="USAGE", seat_count=None, unit_price=None),
        "Admin User",
    )
    recorded = client.put(
        f"/api/software/subscriptions/{plan.id}/usage/2026-11",
        headers=auth_headers,
        json={"amount": "100.00"},
    )
    assert recorded.status_code == 200, recorded.text
    first = _usage_row(db, "RECORDED")
    assert _change(first, "amount", "usage_entry")["old"] is None
    assert Decimal(str(_change(first, "amount", "usage_entry")["new"])) == Decimal("100.00")
    _web_actor(first, admin_user)

    corrected = client.put(
        f"/api/software/subscriptions/{plan.id}/usage/2026-11",
        headers=auth_headers,
        json={"amount": "125.50"},
    )
    assert corrected.status_code == 200, corrected.text
    second = _usage_row(db, "CORRECTED")
    assert Decimal(str(_change(second, "amount", "usage_entry")["old"])) == Decimal("100.00")
    assert Decimal(str(_change(second, "amount", "usage_entry")["new"])) == Decimal("125.50")

    removed = client.delete(f"/api/software/subscriptions/{plan.id}/usage/2026-11", headers=auth_headers)
    assert removed.status_code == 204, removed.text
    third = _usage_row(db, "REMOVED")
    assert Decimal(str(_change(third, "amount", "usage_entry")["old"])) == Decimal("125.50")
    assert _change(third, "amount", "usage_entry")["new"] is None


def _usage_row(db: Session, operation: str) -> AuditLog:
    db.expire_all()
    rows = [
        row
        for row in db.query(AuditLog).filter(AuditLog.action == "UPDATED", AuditLog.entity_type == "software")
        if ((row.details or {}).get("usage_entry") or {}).get("operation") == operation
    ]
    assert len(rows) == 1, [(row.action, row.details) for row in rows]
    return rows[0]


@pytest.mark.integration
def test_a_failed_audit_insert_rolls_the_business_change_back(
    client: TestClient, auth_headers: dict, available_asset: Asset, employee_a: Employee, db: Session, monkeypatch
):
    def fail(*_args, **_kwargs):
        raise RuntimeError("audit insert failed")

    monkeypatch.setattr("app.services.audit_trail._build_rows", fail)
    before = db.query(AuditLog).count()
    with pytest.raises(RuntimeError, match="audit insert failed"):
        client.post(
            "/api/assignments",
            headers=auth_headers,
            json={"asset_id": available_asset.id, "employee_id": employee_a.id, "assigned_date": TODAY},
        )
    db.rollback()
    assert db.get(Asset, available_asset.id).status == "AVAILABLE"
    assert db.query(AuditLog).count() == before
    from app.models.asset import AssetAssignment

    assert db.query(AssetAssignment).filter(AssetAssignment.asset_id == available_asset.id).count() == 0


@pytest.mark.integration
def test_background_email_names_the_person_who_queued_it_and_the_process_that_sent_it(
    db: Session, admin_user: User
):
    sent_row = _outbox(db, admin_user, "Queued purchase order")
    with acting_as("system"):
        assert notifications.attempt(db, sent_row, READY, sender=lambda *_a, **_k: None) is True
    db.commit()
    sent = _one(db, "EMAIL_SENT")
    assert sent.actor_user_id == admin_user.id
    assert sent.actor_name == admin_user.full_name
    assert sent.actor_email == admin_user.email
    assert sent.source == "system"
    assert sent.details["processed_by"] == "system"
    assert sent.details["initiated_by_email"] == admin_user.email

    failed_row = _outbox(db, admin_user, "Queued repair request")
    failed_row.attempts = 2

    def fail(*_args, **_kwargs):
        raise MailError("mailbox down")

    with acting_as("system"):
        assert notifications.attempt(db, failed_row, READY, sender=fail) is False
    db.commit()
    failed = _one(db, "EMAIL_FAILED")
    assert failed.actor_email == admin_user.email
    assert failed.source == "system"
    assert failed.details["processed_by"] == "system"
    assert "mailbox down" in (failed.summary or "")

    retry_row = _outbox(db, admin_user, "Queued reminder")
    with acting_as("system"):
        assert notifications.attempt(db, retry_row, READY, sender=fail) is False
    db.commit()
    retry = _one(db, "EMAIL_RETRY_SCHEDULED")
    assert retry.actor_user_id == admin_user.id
    assert retry.source == "system"
    assert retry.details["processed_by"] == "system"


def _outbox(db: Session, user: User, subject: str) -> EmailOutbox:
    row = EmailOutbox(
        to_addrs="vendor@example.com",
        subject=subject,
        body="Please confirm.",
        status="QUEUED",
        created_by=user.full_name,
        created_by_email=user.email,
        created_by_user_id=user.id,
        next_attempt_at=datetime.now(timezone.utc),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


@pytest.mark.integration
def test_the_actor_snapshot_survives_deactivation_and_deletion(
    client: TestClient, auth_headers: dict, user_with_permissions, available_asset: Asset, employee_a: Employee, db: Session
):
    actor = user_with_permissions(email="actor@test.com", permissions={"assignments": "write"})
    headers = _login_headers(client, "actor@test.com", "UserPass123!")
    assigned = client.post(
        "/api/assignments",
        headers=headers,
        json={"asset_id": available_asset.id, "employee_id": employee_a.id, "assigned_date": TODAY},
    )
    assert assigned.status_code == 201, assigned.text
    row = _one(db, "ASSIGNED", asset_id=available_asset.id)
    assert row.actor_name == "Limited User"
    assert row.actor_email == "actor@test.com"

    deactivated = client.put(f"/api/users/{actor.id}", headers=auth_headers, json={"is_active": False})
    assert deactivated.status_code == 200, deactivated.text
    db.expire_all()
    kept = db.get(AuditLog, row.id)
    assert kept.actor_name == "Limited User" and kept.actor_email == "actor@test.com"
    assert db.query(AuditEvent).filter(AuditEvent.action == "USER_UPDATED", AuditEvent.target == "actor@test.com").count() == 1

    deleted = client.delete(f"/api/users/{actor.id}", headers=auth_headers)
    assert deleted.status_code == 204, deleted.text
    db.expire_all()
    kept = db.get(AuditLog, row.id)
    assert kept.actor_user_id == actor.id
    assert kept.actor_name == "Limited User"
    assert kept.actor_email == "actor@test.com"
    assert db.get(User, actor.id) is None
    assert db.query(AuditEvent).filter(AuditEvent.action == "USER_DELETED", AuditEvent.target == "actor@test.com").one()


@pytest.mark.integration
def test_assets_read_can_open_one_asset_history_but_not_the_audit_log(
    client: TestClient, user_with_permissions, available_asset: Asset
):
    """Current policy, recorded so a later change is a decision rather than a surprise."""
    user_with_permissions(email="reader@test.com", permissions={"assets": "read"})
    headers = _login_headers(client, "reader@test.com", "UserPass123!")
    history = client.get(f"/api/assets/{available_asset.id}/history", headers=headers)
    assert history.status_code == 200, history.text
    body = history.json()
    assert isinstance(body, dict)
    assert {"items", "total", "limit", "truncated"} <= set(body)
    assert body["items"]
    assert body["truncated"] is False
    assert client.get("/api/audit-logs", headers=headers).status_code == 403
    assert client.get("/api/audit-logs/export", headers=headers).status_code == 403


@pytest.mark.integration
def test_history_and_export_say_when_records_were_left_out(
    client: TestClient, auth_headers: dict, available_asset: Asset, monkeypatch
):
    monkeypatch.setattr("app.routers.audit.HISTORY_LIMIT", 1)
    monkeypatch.setattr("app.routers.audit.EXPORT_LIMIT", 1)
    edited = client.put(
        f"/api/assets/{available_asset.id}",
        headers=auth_headers,
        json={"notes": "Moved to shelf C"},
    )
    assert edited.status_code == 200, edited.text

    history = client.get(f"/api/assets/{available_asset.id}/history", headers=auth_headers)
    assert history.status_code == 200, history.text
    body = history.json()
    assert body["limit"] == 1
    assert body["total"] >= 2
    assert body["truncated"] is True
    assert len(body["items"]) == 1

    export = client.get(f"/api/audit-logs/export?asset_id={available_asset.id}", headers=auth_headers)
    assert export.status_code == 200, export.text
    sheet = load_workbook(BytesIO(export.content)).active
    assert sheet.cell(1, 1).value == "Time (IST)"
    note = sheet.cell(sheet.max_row, 6).value
    assert "newest matching records" in note
    assert "were not included" in note


@pytest.mark.integration
def test_audit_responses_hide_nested_secrets_without_changing_the_stored_row(
    client: TestClient, auth_headers: dict, available_asset: Asset, db: Session
):
    db.add(
        AuditLog(
            entity_type="asset",
            entity_id=available_asset.id,
            asset_id=available_asset.id,
            action="UPDATED",
            summary="A connection setting was recorded",
            source="web",
            actor_email="admin@test.com",
            details={
                "location": "HQ",
                "smtp_password": "plain-secret",
                "connection": {"API_KEY": "nested-key", "host": "mail.example.com"},
                "attempts": [{"token": "row-token", "status": "failed"}],
            },
            changes=[
                {"entity": "asset", "id": available_asset.id, "field": "notes", "old": "Shelf A", "new": "Shelf B"},
                {"entity": "asset", "id": available_asset.id, "field": "api_key", "old": None, "new": "stored-key"},
                {
                    "entity": "asset",
                    "id": available_asset.id,
                    "field": "notes",
                    "old": {"authorization": "Bearer raw"},
                    "new": "cleared",
                },
            ],
        )
    )
    db.commit()
    stored = db.query(AuditLog).filter(AuditLog.summary == "A connection setting was recorded").one()
    assert stored.details["smtp_password"] == "plain-secret"
    assert stored.details["connection"]["API_KEY"] == "nested-key"

    listed = client.get("/api/audit-logs?q=connection+setting", headers=auth_headers)
    assert listed.status_code == 200, listed.text
    row = next(item for item in listed.json()["items"] if item["summary"] == "A connection setting was recorded")
    assert row["details"]["location"] == "HQ"
    assert row["details"]["smtp_password"] == "[hidden]"
    assert row["details"]["connection"]["API_KEY"] == "[hidden]"
    assert row["details"]["connection"]["host"] == "mail.example.com"
    assert row["details"]["attempts"][0]["token"] == "[hidden]"
    assert row["details"]["attempts"][0]["status"] == "failed"
    notes = [change for change in row["changes"] if change["field"] == "notes"]
    assert notes[0]["old"] == "Shelf A" and notes[0]["new"] == "Shelf B"
    assert notes[1]["old"]["authorization"] == "[hidden]"
    secret = next(change for change in row["changes"] if change["field"] == "api_key")
    assert secret["old"] is None and secret["new"] == "[hidden]"
    assert "plain-secret" not in listed.text
    assert "nested-key" not in listed.text
    assert "row-token" not in listed.text
    assert "stored-key" not in listed.text

    history = client.get(f"/api/assets/{available_asset.id}/history", headers=auth_headers)
    assert history.status_code == 200, history.text
    payload = history.json()
    assert {"items", "total", "limit", "truncated"} <= set(payload)
    history_row = next(item for item in payload["items"] if item["summary"] == "A connection setting was recorded")
    assert history_row["details"]["smtp_password"] == "[hidden]"
    assert history_row["details"]["connection"]["host"] == "mail.example.com"
    assert "plain-secret" not in history.text

    db.expire_all()
    stored = db.get(AuditLog, stored.id)
    assert stored.details["smtp_password"] == "plain-secret"
    assert stored.details["connection"]["API_KEY"] == "nested-key"
    assert stored.changes[1]["new"] == "stored-key"
