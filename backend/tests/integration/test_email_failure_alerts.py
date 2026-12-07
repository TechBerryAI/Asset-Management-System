"""A vendor email that fails for good is reported to the person who sent it, and to nobody else.

SMTP is replaced by a controllable fake; nothing is sent for real."""

from __future__ import annotations

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.models.audit_log import AuditLog
from app.models.email import EmailOutbox
from app.models.user import User
from app.models.vendor import Vendor
from app.services import email_jobs, notifications
from app.services.mail import MailError, SmtpConfig
from tests.fixtures.users import _login_headers

PASSWORD = "Reader2026Pass!"
SECRET = "s3cr3t-smtp-pass"
READY = SmtpConfig(host="smtp.test", port=587, use_tls=True, username="mailer@testco.com", password=SECRET, from_address="mailer@testco.com")
SHARED_IT_MAILBOX = "shared-it@testco.com"


class FakeSmtp:
    """Records what is sent. It can refuse everything, refuse some addresses, or fail only the first calls."""

    def __init__(self) -> None:
        self.sent: list[dict] = []
        self.calls = 0
        self.fail_all = False
        self.fail_first = 0
        self.refuse: set[str] = set()
        self.error = "Sending failed: ConnectionRefusedError"

    def __call__(self, config, *, to, cc, subject, body, attachments=None, reply_to=None):
        self.calls += 1
        if self.fail_all or self.calls <= self.fail_first:
            raise MailError(self.error)
        if any(address in self.refuse for address in to):
            raise MailError("The mail server refused the recipient address.")
        self.sent.append({"to": list(to), "subject": subject, "body": body})


@pytest.fixture
def smtp(monkeypatch, db: Session) -> FakeSmtp:
    fake = FakeSmtp()
    monkeypatch.setattr(notifications, "send_message", fake)
    monkeypatch.setattr(notifications, "smtp_config", lambda d: READY)
    # A shared IT mailbox is configured on purpose: it must never be used for failure alerts.
    notifications.save_smtp_settings(db, {"it_admin_email": SHARED_IT_MAILBOX}, "Admin")
    return fake


@pytest.fixture
def vendor(db: Session) -> Vendor:
    row = Vendor(vendor_code="VEN-ALR", name="Alpha Systems", sales_email="orders@alpha.example.com", status="Active")
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


@pytest.fixture
def staff(client: TestClient, auth_headers: dict) -> dict:
    out = {}
    for key, name in (("rahul", "Rahul Roshan"), ("second", "Second IT"), ("other", "Other User")):
        made = client.post(
            "/api/users",
            headers=auth_headers,
            json={"email": f"{key}@testco.com", "full_name": name, "password": PASSWORD, "department": "IT Admin"},
        )
        assert made.status_code == 201, made.text
        out[key] = {"id": made.json()["id"], "email": f"{key}@testco.com", "headers": _login_headers(client, f"{key}@testco.com", PASSWORD)}
    return out


def send_po(client: TestClient, who: dict, vendor: Vendor, **extra):
    body = {
        "template_code": "PURCHASE_ORDER",
        "vendor_ids": [vendor.id],
        "item_description": "Dell Latitude 5450",
        "quantity": 2,
        "po_number": "PO-2026-100",
        "send": True,
        **extra,
    }
    response = client.post("/api/email/compose", headers=who["headers"], json=body)
    assert response.status_code == 201, response.text
    return response.json()[0]


def drain(db: Session, rounds: int = 8) -> None:
    """Let every waiting retry come due and run the job, as the background worker would."""
    for _ in range(rounds):
        db.query(EmailOutbox).filter(EmailOutbox.status == "QUEUED").update({EmailOutbox.next_attempt_at: notifications.now_utc() - timedelta(seconds=1)})
        db.commit()
        notifications.process_due(db)
    db.expire_all()


def alerts(db: Session) -> list[EmailOutbox]:
    return db.query(EmailOutbox).filter(EmailOutbox.kind == "ALERT").order_by(EmailOutbox.id).all()


def events(db: Session, action: str) -> list[AuditLog]:
    return db.query(AuditLog).filter(AuditLog.action == action).order_by(AuditLog.id).all()


def test_1_rahul_sends_a_purchase_order_and_smtp_fails_only_rahul_is_told(client, staff, vendor, smtp, db: Session):
    smtp.fail_all = True
    smtp.error = f"Sending failed: login password={SECRET} refused"  # a secret must never reach the alert
    sent = send_po(client, staff["rahul"], vendor)
    assert (sent["status"], sent["attempts"]) == ("QUEUED", 1)
    drain(db)
    original = db.get(EmailOutbox, sent["id"])
    assert (original.status, original.attempts) == ("FAILED", 3)

    (alert,) = alerts(db)
    assert alert.to_addrs == staff["rahul"]["email"]
    assert alert.subject == "Purchase Order Email Failed"
    for must_have in (original.reference_no, "Alpha Systems", "orders@alpha.example.com", "Failed at:", "check the vendor's email address and the SMTP settings", "send it again from the application"):
        assert must_have in alert.body, must_have
    assert SECRET not in alert.body and SECRET not in alert.subject and "[hidden]" in alert.body
    # Nobody else was addressed: not the shared IT mailbox, not the other IT admins, not the vendor.
    everyone = {a.strip() for row in db.query(EmailOutbox).all() for a in row.to_addrs.split(",")}
    assert everyone == {"orders@alpha.example.com", staff["rahul"]["email"]}
    assert SHARED_IT_MAILBOX not in everyone and staff["second"]["email"] not in everyone
    assert len(events(db, "EMAIL_FAILURE_ALERT_QUEUED")) == 1


def test_2_a_different_it_admin_sends_and_only_that_admin_is_told(client, staff, vendor, smtp, db: Session):
    smtp.fail_all = True
    send_po(client, staff["second"], vendor)
    drain(db)
    (alert,) = alerts(db)
    assert alert.to_addrs == staff["second"]["email"]
    assert staff["rahul"]["email"] not in {a.strip() for row in db.query(EmailOutbox).all() for a in row.to_addrs.split(",")}


def test_3_an_invalid_vendor_address_alerts_only_the_sender(client, staff, vendor, smtp, db: Session, auth_headers):
    vendor.sales_email = "not-an-email"
    db.commit()
    smtp.refuse = {"not-an-email"}
    sent = send_po(client, staff["rahul"], vendor)
    drain(db)
    assert db.get(EmailOutbox, sent["id"]).status == "FAILED"
    (alert,) = alerts(db)
    assert alert.to_addrs == staff["rahul"]["email"] and "not-an-email" in alert.body  # the address that was tried is shown
    assert "refused the recipient address" in alert.body
    assert all("not-an-email" not in s["to"] for s in smtp.sent)


def test_4_a_temporary_failure_that_succeeds_on_retry_sends_no_alert(client, staff, vendor, smtp, db: Session):
    smtp.fail_first = 1
    sent = send_po(client, staff["rahul"], vendor)
    assert sent["status"] == "QUEUED"
    drain(db)
    row = db.get(EmailOutbox, sent["id"])
    assert (row.status, row.attempts) == ("SENT", 2)
    assert alerts(db) == [] and row.failure_alerted_at is None
    assert events(db, "EMAIL_FAILURE_ALERT_QUEUED") == [] and events(db, "EMAIL_FAILURE_ALERT_NOT_SENT") == []
    assert [s["to"] for s in smtp.sent] == [["orders@alpha.example.com"]]


def test_5_when_every_attempt_fails_exactly_one_alert_is_sent_and_not_before(client, staff, vendor, smtp, db: Session):
    smtp.fail_all = True
    sent = send_po(client, staff["rahul"], vendor)
    # Attempt 1 failed and attempt 2 fails: still retrying, so nobody is told yet.
    db.query(EmailOutbox).filter(EmailOutbox.id == sent["id"]).update({EmailOutbox.next_attempt_at: notifications.now_utc() - timedelta(seconds=1)})
    db.commit()
    notifications.process_due(db)
    db.expire_all()
    assert (db.get(EmailOutbox, sent["id"]).status, db.get(EmailOutbox, sent["id"]).attempts) == ("QUEUED", 2)
    assert alerts(db) == []
    drain(db)
    assert db.get(EmailOutbox, sent["id"]).status == "FAILED"
    assert len(alerts(db)) == 1


def test_6_processing_the_same_failed_job_again_never_duplicates_the_alert(client, staff, vendor, smtp, db: Session):
    smtp.fail_all = True
    sent = send_po(client, staff["rahul"], vendor)
    drain(db, rounds=2)  # attempts 2 and 3: the email fails for good and its alert is queued
    smtp.fail_all = False
    drain(db)  # the mail server is back: the alert goes out
    assert len(alerts(db)) == 1 and alerts(db)[0].status == "SENT"
    row = db.get(EmailOutbox, sent["id"])
    factory = sessionmaker(bind=db.get_bind())
    for _ in range(3):
        email_jobs.run_once(factory, reminders=True)
        notifications.process_due(db)
        notifications.attempt(db, row)
        notifications._alert_failure(db, row)  # even a direct second call
        db.commit()
    db.expire_all()
    assert len(alerts(db)) == 1
    assert len(events(db, "EMAIL_FAILURE_ALERT_QUEUED")) == 1
    assert [s["to"] for s in smtp.sent if s["subject"] == "Purchase Order Email Failed"] == [[staff["rahul"]["email"]]]


def test_6b_a_new_terminal_failure_after_a_manual_retry_is_reported_once_more(client, staff, vendor, smtp, db: Session):
    smtp.fail_all = True
    sent = send_po(client, staff["rahul"], vendor)
    drain(db)
    assert len(alerts(db)) == 1
    retried = client.post(f"/api/email/outbox/{sent['id']}/retry", headers=staff["rahul"]["headers"])
    assert retried.status_code == 200
    drain(db)
    assert db.get(EmailOutbox, sent["id"]).status == "FAILED"
    assert len(alerts(db)) == 2 and {a.to_addrs for a in alerts(db)} == {staff["rahul"]["email"]}


def test_7_a_sender_without_a_usable_address_is_logged_and_nobody_else_is_used(client, staff, vendor, smtp, db: Session):
    smtp.fail_all = True
    # (a) the sender's registered address is not valid
    sent = send_po(client, staff["rahul"], vendor)
    db.query(User).filter(User.id == staff["rahul"]["id"]).update({"email": "not-an-address"})
    db.commit()
    drain(db)
    assert db.get(EmailOutbox, sent["id"]).status == "FAILED"
    assert alerts(db) == []
    (note,) = events(db, "EMAIL_FAILURE_ALERT_NOT_SENT")
    assert "no valid email address" in note.summary and "Nobody else was told" in note.summary
    # (b) the sender's account was removed after the email was queued
    second = send_po(client, staff["second"], vendor)
    db.query(EmailOutbox).filter(EmailOutbox.id == second["id"]).update({EmailOutbox.created_by_user_id: None})  # what the database does when the account is deleted
    db.commit()
    drain(db)
    assert db.get(EmailOutbox, second["id"]).status == "FAILED"
    assert db.get(EmailOutbox, second["id"]).created_by_user_id is None
    assert len(events(db, "EMAIL_FAILURE_ALERT_NOT_SENT")) == 2
    assert "no sending user is recorded" in events(db, "EMAIL_FAILURE_ALERT_NOT_SENT")[1].summary
    # (c) the sender is no longer active
    third = send_po(client, staff["other"], vendor)
    db.query(User).filter(User.id == staff["other"]["id"]).update({"is_active": False})
    db.commit()
    drain(db)
    assert "no longer active" in events(db, "EMAIL_FAILURE_ALERT_NOT_SENT")[2].summary
    assert alerts(db) == []
    addressed = {a.strip() for row in db.query(EmailOutbox).all() for a in row.to_addrs.split(",")}
    assert addressed == {"orders@alpha.example.com"}  # not the shared mailbox, not anyone else


def test_8_background_jobs_and_retries_keep_the_original_sender(client, staff, vendor, smtp, db: Session):
    smtp.fail_all = True
    sent = send_po(client, staff["rahul"], vendor)
    factory = sessionmaker(bind=db.get_bind())
    db.query(EmailOutbox).update({EmailOutbox.next_attempt_at: notifications.now_utc() - timedelta(seconds=1)})
    db.commit()
    email_jobs.run_once(factory, reminders=False)  # the background job, not a request
    client.post(f"/api/email/outbox/{sent['id']}/retry", headers=staff["second"]["headers"])  # someone else retries it
    db.expire_all()
    assert db.get(EmailOutbox, sent["id"]).created_by_user_id == staff["rahul"]["id"]
    drain(db)
    assert {a.to_addrs for a in alerts(db)} == {staff["rahul"]["email"]}  # the retry did not make the retrier the recipient

    # A reminder made by the system for a vendor who has not replied belongs to the person who sent the first email.
    smtp.fail_all = False
    quote = send_po(client, staff["rahul"], vendor, template_code="QUOTATION_REQUEST")
    assert db.get(EmailOutbox, quote["id"]).status == "SENT"
    db.query(EmailOutbox).filter(EmailOutbox.id == quote["id"]).update({EmailOutbox.next_reminder_at: notifications.now_utc() - timedelta(hours=1)})
    db.commit()
    notifications.process_reminders(db)
    db.expire_all()
    reminder = db.query(EmailOutbox).filter(EmailOutbox.kind == "REMINDER").one()
    assert reminder.created_by_user_id == staff["rahul"]["id"]


def test_9_the_recipient_cannot_be_chosen_or_redirected_by_a_request(client, staff, vendor, smtp, db: Session):
    smtp.fail_all = True
    sent = send_po(
        client,
        staff["rahul"],
        vendor,
        created_by_user_id=staff["second"]["id"],
        created_by_email=staff["second"]["email"],
        alert_email="attacker@elsewhere.example.org",
        alert_to=[staff["second"]["email"]],
    )
    assert db.get(EmailOutbox, sent["id"]).created_by_user_id == staff["rahul"]["id"]
    drain(db)
    (alert,) = alerts(db)
    assert alert.to_addrs == staff["rahul"]["email"]
    # Someone else can neither see, retry nor cancel the alert, and the outbox list is for Admins.
    other = staff["second"]["headers"]
    assert client.get("/api/email/outbox", headers=other).status_code == 403
    assert client.post(f"/api/email/outbox/{alert.id}/retry", headers=other).status_code == 403
    assert client.post(f"/api/email/outbox/{alert.id}/cancel", headers=other).status_code == 403
    assert all(row["kind"] != "ALERT" for row in client.get(f"/api/vendors/{vendor.id}/emails", headers=other).json())
    admin_view = client.get("/api/email/outbox", headers=staff["rahul"]["headers"])
    assert admin_view.status_code == 403  # an IT Admin department user is not the Admin role


def test_10_a_failed_alert_never_starts_a_loop(client, staff, vendor, smtp, db: Session):
    smtp.fail_all = True  # the mail server is down for the alert too
    sent = send_po(client, staff["rahul"], vendor)
    drain(db, rounds=12)
    (alert,) = alerts(db)
    assert db.get(EmailOutbox, sent["id"]).status == "FAILED"
    assert (alert.status, alert.attempts) == ("FAILED", 3)
    assert db.query(EmailOutbox).filter(EmailOutbox.kind == "ALERT", EmailOutbox.parent_id == alert.id).count() == 0
    assert db.query(EmailOutbox).count() == 2  # the email and its one alert, nothing more
    assert len(events(db, "EMAIL_FAILURE_ALERT_UNDELIVERED")) == 1
    drain(db, rounds=4)
    assert db.query(EmailOutbox).count() == 2


def test_a_successful_purchase_order_email_still_goes_to_the_vendor_and_records_the_sender(client, staff, vendor, smtp, db: Session):
    sent = send_po(client, staff["rahul"], vendor)
    assert sent["status"] == "SENT"
    row = db.get(EmailOutbox, sent["id"])
    assert row.created_by_user_id == staff["rahul"]["id"] and row.failure_alerted_at is None
    assert [s["to"] for s in smtp.sent] == [["orders@alpha.example.com"]] and alerts(db) == []
