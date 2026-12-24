"""SMTP vendor emails (plan item 3). A fake mail server records what would be sent."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.asset import Asset
from app.models.audit_log import AuditLog
from app.models.email import EmailOutbox
from app.models.user import User
from app.models.vendor import Vendor
from app.services import notifications
from app.services.mail import MailError, SmtpConfig
from tests.fixtures.users import _login_headers

READY = SmtpConfig(
    host="smtp.test", port=587, use_tls=True, username="it@company.example.com", password="x", from_address="it@company.example.com"
)


class FakeMailServer:
    def __init__(self) -> None:
        self.sent: list[dict] = []
        self.fail = False

    def __call__(self, config, *, to, cc, subject, body, attachments=None, reply_to=None):
        if self.fail:
            raise MailError("Sending failed: ConnectionRefusedError")
        self.sent.append({"to": to, "cc": cc, "subject": subject, "body": body, "attachments": attachments or []})


@pytest.fixture
def mail(monkeypatch) -> FakeMailServer:
    server = FakeMailServer()
    monkeypatch.setattr(notifications, "send_message", server)
    monkeypatch.setattr(notifications, "smtp_config", lambda db: READY)
    return server


@pytest.fixture
def repair_vendor(db: Session) -> Vendor:
    vendor = Vendor(
        vendor_code="VEN-REP",
        name="QuickFix Services",
        contact_person="Ravi",
        email="info@quickfix.example.com",
        repair_email="repairs@quickfix.example.com",
        sales_email="sales@quickfix.example.com",
        cc_emails="manager@quickfix.example.com",
        expected_reply_days=2,
        status="Active",
    )
    db.add(vendor)
    db.commit()
    db.refresh(vendor)
    return vendor


@pytest.fixture
def repair_id(client: TestClient, auth_headers: dict, available_asset: Asset, repair_vendor: Vendor) -> int:
    response = client.post(
        "/api/repairs",
        headers=auth_headers,
        json={
            "asset_id": available_asset.id,
            "repair_date": date.today().isoformat(),
            "problem": "Screen flickers",
            "repair_vendor": repair_vendor.name,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _send(client, headers, repair_id, vendor, **overrides):
    draft = client.get(f"/api/repairs/{repair_id}/email-draft?vendor_id={vendor.id}", headers=headers).json()
    body = {
        "vendor_id": vendor.id,
        "to": draft["to"],
        "cc": draft["cc"],
        "subject": draft["subject"],
        "body": draft["body"],
        **overrides,
    }
    return client.post(f"/api/repairs/{repair_id}/email", headers=headers, json=body)


@pytest.mark.integration
def test_draft_uses_the_vendor_repair_address_and_a_reference(
    client: TestClient, auth_headers: dict, repair_id: int, repair_vendor: Vendor, available_asset: Asset, mail
):
    draft = client.get(f"/api/repairs/{repair_id}/email-draft", headers=auth_headers).json()
    reference = f"AM-REP-{repair_id:05d}"
    assert draft["vendor_id"] == repair_vendor.id  # matched by the repair's vendor name
    assert draft["to"] == ["repairs@quickfix.example.com"]
    assert draft["cc"] == ["manager@quickfix.example.com"]
    assert draft["subject"].startswith(f"[{reference}] Repair request")
    assert available_asset.serial_number in draft["subject"]
    assert "Screen flickers" in draft["body"]


@pytest.mark.integration
def test_sent_email_is_kept_with_the_repair_and_in_the_audit_trail(
    client: TestClient, auth_headers: dict, repair_id: int, repair_vendor: Vendor, available_asset: Asset, mail, db: Session
):
    response = _send(client, auth_headers, repair_id, repair_vendor)
    assert response.status_code == 201, response.text
    assert response.json()["status"] == "SENT"
    assert mail.sent[0]["to"] == ["repairs@quickfix.example.com"]

    history = client.get(f"/api/repairs/{repair_id}/emails", headers=auth_headers).json()
    assert [e["status"] for e in history] == ["SENT"]
    assert history[0]["next_reminder_at"] is not None
    assert client.get(f"/api/vendors/{repair_vendor.id}/emails", headers=auth_headers).json()[0]["id"] == history[0]["id"]

    actions = {r.action for r in db.query(AuditLog).filter(AuditLog.asset_id == available_asset.id)}
    assert {"EMAIL_QUEUED", "EMAIL_SENT"} <= actions


@pytest.mark.integration
def test_mail_only_goes_to_the_vendor_or_inside_the_company(
    client: TestClient, auth_headers: dict, repair_id: int, repair_vendor: Vendor, mail
):
    stranger = _send(client, auth_headers, repair_id, repair_vendor, to=["someone@else.example.com"])
    assert stranger.status_code == 400
    assert "not one of this vendor's addresses" in stranger.json()["detail"]
    outside_cc = _send(client, auth_headers, repair_id, repair_vendor, cc=["friend@elsewhere.example.org"])
    assert outside_cc.status_code == 400
    assert mail.sent == []


@pytest.mark.integration
def test_failed_send_retries_then_fails_and_alerts_only_the_person_who_sent_it(
    client: TestClient, auth_headers: dict, repair_id: int, repair_vendor: Vendor, mail, db: Session
):
    # The shared IT admin address is still used for vendor no-reply escalations, never for failure alerts.
    notifications.save_smtp_settings(db, {"it_admin_email": "it-admin@company.example.com"}, "Admin")
    sender = db.query(User).filter(User.role == "Admin").first()
    mail.fail = True
    first = _send(client, auth_headers, repair_id, repair_vendor).json()
    assert (first["status"], first["attempts"]) == ("QUEUED", 1)
    assert first["last_error"]

    for _ in range(2):
        db.query(EmailOutbox).filter(EmailOutbox.id == first["id"]).update(
            {EmailOutbox.next_attempt_at: notifications.now_utc() - timedelta(seconds=1)}
        )
        db.commit()
        notifications.process_due(db)
    db.expire_all()
    row = db.get(EmailOutbox, first["id"])
    assert (row.status, row.attempts) == ("FAILED", 3)
    alert = db.query(EmailOutbox).filter(EmailOutbox.kind == "ALERT").one()
    assert alert.to_addrs == sender.email and alert.to_addrs != "it-admin@company.example.com"
    assert alert.subject == "Repair Request Email Failed"

    mail.fail = False
    retried = client.post(f"/api/email/outbox/{row.id}/retry", headers=auth_headers).json()
    assert retried["status"] == "SENT"


@pytest.mark.integration
def test_two_reminders_then_escalation_and_a_reply_stops_them(
    client: TestClient, auth_headers: dict, repair_id: int, repair_vendor: Vendor, mail, db: Session
):
    notifications.save_smtp_settings(db, {"it_admin_email": "it-admin@company.example.com", "max_reminders": 2}, "Admin")
    sent = _send(client, auth_headers, repair_id, repair_vendor).json()

    def due_now():
        db.query(EmailOutbox).filter(EmailOutbox.id == sent["id"]).update(
            {EmailOutbox.next_reminder_at: notifications.now_utc() - timedelta(minutes=1)}
        )
        db.commit()
        notifications.process_reminders(db)
        notifications.process_due(db)

    due_now()
    due_now()
    reminders = [m for m in mail.sent if "Reminder" in m["subject"]]
    assert len(reminders) == 2
    assert all(f"AM-REP-{repair_id:05d}" in m["subject"] for m in reminders)
    due_now()
    db.expire_all()
    root = db.get(EmailOutbox, sent["id"])
    assert root.escalated_at is not None
    assert mail.sent[-1]["to"] == ["it-admin@company.example.com"]
    assert "escalated" in mail.sent[-1]["subject"]
    recorded = [
        row for row in db.query(AuditLog).filter(AuditLog.asset_id == root.asset_id)
        if row.action == "VENDOR_ESCALATED" or "VENDOR_ESCALATED" in ((row.details or {}).get("actions") or [])
    ]
    assert len(recorded) == 1
    escalated = recorded[0]
    assert escalated.actor_email == "admin@test.com"
    assert escalated.source == "system"
    assert escalated.details["processed_by"] == "system"
    assert escalated.details["initiated_by_email"] == "admin@test.com"


@pytest.mark.integration
def test_marking_a_reply_stops_reminders(
    client: TestClient, auth_headers: dict, repair_id: int, repair_vendor: Vendor, mail, db: Session
):
    sent = _send(client, auth_headers, repair_id, repair_vendor).json()
    replied = client.post(f"/api/email/outbox/{sent['id']}/replied", headers=auth_headers)
    assert replied.status_code == 200
    db.query(EmailOutbox).filter(EmailOutbox.id == sent["id"]).update(
        {EmailOutbox.next_reminder_at: notifications.now_utc() - timedelta(minutes=1)}
    )
    db.commit()
    assert notifications.process_reminders(db) == 0


@pytest.mark.integration
def test_quotation_request_goes_to_each_vendor_sales_address(
    client: TestClient, auth_headers: dict, repair_vendor: Vendor, vendor_a: Vendor, mail
):
    response = client.post(
        "/api/email/compose",
        headers=auth_headers,
        json={
            "template_code": "QUOTATION_REQUEST",
            "vendor_ids": [repair_vendor.id, vendor_a.id],
            "item_description": "Dell Latitude 5450",
            "specifications": "i7, 16 GB, 512 GB SSD",
            "quantity": 5,
        },
    )
    assert response.status_code == 201, response.text
    rows = response.json()
    assert [r["to_addrs"] for r in rows] == ["sales@quickfix.example.com", "vendora@example.com"]
    assert all(r["subject"].startswith("[AM-PUR-") for r in rows)
    assert "Quantity: 5" in mail.sent[0]["body"]


@pytest.mark.integration
def test_templates_keep_the_reference_and_only_admins_edit_them(
    client: TestClient, auth_headers: dict, user_with_permissions, mail
):
    bad = client.put(
        "/api/email/templates/REPAIR_REQUEST",
        headers=auth_headers,
        json={"subject": "Repair please", "body": "Hello", "active": True},
    )
    assert bad.status_code == 400
    good = client.put(
        "/api/email/templates/REPAIR_REQUEST",
        headers=auth_headers,
        json={"subject": "[{{reference}}] Please repair {{asset_name}}", "body": "Hello {{contact_person}}", "active": True},
    )
    assert good.status_code == 200 and good.json()["customized"] is True
    user_with_permissions(email="tech@test.com", permissions={"repairs": "write"})
    tech = _login_headers(client, "tech@test.com", "UserPass123!")
    assert client.get("/api/email/templates", headers=tech).status_code == 403
    assert client.get("/api/settings/smtp", headers=tech).status_code == 403


@pytest.mark.integration
def test_smtp_settings_never_hold_the_password(client: TestClient, auth_headers: dict):
    saved = client.put(
        "/api/settings/smtp",
        headers=auth_headers,
        json={"host": "smtp.office365.com", "port": 587, "use_tls": True, "username": "it@company.example.com",
              "from_address": "it@company.example.com", "password": "secret"},
    )
    assert saved.status_code == 200, saved.text
    body = saved.json()
    assert body["host"] == "smtp.office365.com"
    assert "password" not in body
    assert "password_set" in body


@pytest.mark.integration
def test_vendor_email_fields_are_validated(client: TestClient, auth_headers: dict, vendor_a: Vendor):
    bad = client.put(f"/api/vendors/{vendor_a.id}", headers=auth_headers, json={"cc_emails": "ok@x.example.com, not-an-email"})
    assert bad.status_code == 422
    good = client.put(
        f"/api/vendors/{vendor_a.id}",
        headers=auth_headers,
        json={"repair_email": "fix@vendora.example.com", "cc_emails": "A@x.example.com; b@y.example.com", "expected_reply_days": 3},
    )
    assert good.status_code == 200, good.text
    assert good.json()["cc_emails"] == "a@x.example.com, b@y.example.com"
