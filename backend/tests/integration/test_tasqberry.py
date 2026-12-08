"""TasQBerry integration (plan item 1) against a mocked TasQBerry. Nothing leaves this machine."""

from __future__ import annotations

import json
import time
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.asset import Asset, AssetAssignment
from app.models.audit_log import AuditLog
from app.models.employee import Employee
from app.models.integration import AssetTicket, AssetTicketComment, IntegrationEvent
from app.services import integration_core as core
from app.services import tasqberry
from tests.fixtures.users import _login_headers

SECRET = "test-shared-secret-123"
PATH = "/api/integrations/tasqberry/events"


class FakeTasqberry:
    """Stands in for TasQBerry's HTTP endpoint."""

    def __init__(self) -> None:
        self.calls: list[dict] = []
        self.fail = False

    def __call__(self, method, url, *, body=None, headers=None, timeout=10):
        self.calls.append({"method": method, "url": url, "body": body, "headers": headers or {}})
        if self.fail:
            return core.DeliveryResult(False, 503, "HTTP 503", 5)
        return core.DeliveryResult(True, 200, None, 5)


@pytest.fixture
def fake(monkeypatch) -> FakeTasqberry:
    server = FakeTasqberry()
    monkeypatch.setattr(core, "http_json", server)
    return server


@pytest.fixture
def enabled(db: Session, monkeypatch):
    monkeypatch.setattr(get_settings(), "tasqberry_webhook_secret", SECRET)
    monkeypatch.setattr(get_settings(), "tasqberry_api_token", "")
    tasqberry.save_settings(db, {"enabled": True}, "Admin")


def _post(client: TestClient, body: dict, event_id: str, *, secret: str = SECRET, stamp: int | None = None, tamper=False):
    raw = json.dumps(body).encode()
    ts = str(stamp if stamp is not None else int(time.time()))
    headers = {
        "X-TasQBerry-Event-Id": event_id,
        "X-TasQBerry-Timestamp": ts,
        "X-TasQBerry-Signature": core.sign(secret, ts, raw),
        "Content-Type": "application/json",
    }
    return client.post(PATH, content=raw + (b" " if tamper else b""), headers=headers)


def _event(ticket_id="TQ-1001", event="ticket.created", **ticket):
    return {
        "event": event,
        "ticket": {
            "id": ticket_id,
            "title": "My laptop is not starting",
            "description": "No power light since this morning",
            "status": "OPEN",
            "severity": "P2",
            "employeeId": "EMP-A",
            "employeeName": "Asha",
            "employeeEmail": "asha@example.com",
            **ticket,
        },
    }


@pytest.mark.integration
def test_switched_off_integration_refuses_everything(client: TestClient, db: Session, monkeypatch):
    monkeypatch.setattr(get_settings(), "tasqberry_webhook_secret", SECRET)
    assert _post(client, _event(), "e-0").status_code == 503
    assert db.query(AssetTicket).count() == 0


@pytest.mark.integration
def test_unsigned_tampered_or_stale_requests_are_refused(client: TestClient, enabled, db: Session):
    assert _post(client, _event(), "e-1", secret="wrong").status_code == 401
    assert _post(client, _event(), "e-2", tamper=True).status_code == 401
    assert _post(client, _event(), "e-3", stamp=int(time.time()) - 3600).status_code == 401
    assert db.query(AssetTicket).count() == 0
    rejected = db.query(IntegrationEvent).filter(IntegrationEvent.status == "REJECTED").all()
    assert len(rejected) == 3
    assert all(r.payload == {"refused_event_id": r.payload["refused_event_id"]} for r in rejected)  # no body kept


@pytest.mark.integration
def test_new_ticket_is_matched_by_asset_code_and_keeps_its_reference(
    client: TestClient, enabled, available_asset: Asset, db: Session
):
    response = _post(client, _event(assetCode=available_asset.asset_code), "e-10")
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "processed"
    ticket = db.query(AssetTicket).one()
    assert (ticket.external_system, ticket.external_ticket_id) == ("TASQBERRY", "TQ-1001")
    assert ticket.asset_id == available_asset.id
    assert (ticket.match_method, ticket.priority, ticket.external_priority) == ("asset_code", "HIGH", "P2")
    assert ticket.ticket_no == f"AM-TKT-{ticket.id:05d}"
    event = db.query(IntegrationEvent).filter(IntegrationEvent.event_id == "e-10").one()
    assert event.status == "PROCESSED"
    assert "employeeEmail" not in event.payload["ticket"]  # matched with it, not stored
    audit = db.query(AuditLog).filter(AuditLog.action == "TICKET_CREATED").one()
    assert (audit.source, audit.asset_id) == ("tasqberry", available_asset.id)


@pytest.mark.integration
def test_repeated_delivery_never_creates_a_second_ticket(client: TestClient, enabled, db: Session):
    assert _post(client, _event(), "e-20").json()["status"] == "processed"
    again = _post(client, _event(), "e-20").json()
    assert again["status"] == "duplicate"
    # A different event id for the same TasQBerry ticket updates it instead.
    assert _post(client, _event(), "e-21").json()["status"] == "processed"
    assert db.query(AssetTicket).count() == 1
    assert db.query(IntegrationEvent).filter(IntegrationEvent.direction == "IN").count() == 2


@pytest.mark.integration
def test_serial_then_the_employees_only_asset_then_manual_match(
    client: TestClient, enabled, auth_headers: dict, available_asset: Asset, employee_a: Employee, db: Session
):
    _post(client, _event("TQ-S", serialNumber=available_asset.serial_number, employeeId=None), "e-30")
    assert db.query(AssetTicket).filter_by(external_ticket_id="TQ-S").one().match_method == "serial_number"

    db.add(AssetAssignment(assignment_code="ASN-77001", asset_id=available_asset.id, assignment_kind="employee",
                           employee_id=employee_a.id, assigned_date=available_asset.purchase_date or available_asset.created_at.date()))
    db.commit()
    _post(client, _event("TQ-E", employeeId=employee_a.employee_code), "e-31")
    by_employee = db.query(AssetTicket).filter_by(external_ticket_id="TQ-E").one()
    assert (by_employee.match_method, by_employee.employee_id) == ("employee_single_asset", employee_a.id)

    _post(client, _event("TQ-N", employeeId="NOBODY"), "e-32")
    unknown = db.query(AssetTicket).filter_by(external_ticket_id="TQ-N").one()
    assert unknown.needs_asset_match is True
    queue = client.get("/api/tickets?needs_match=true", headers=auth_headers).json()
    assert [t["external_ticket_id"] for t in queue] == ["TQ-N"]
    matched = client.post(f"/api/tickets/{unknown.id}/match", headers=auth_headers, json={"asset_id": available_asset.id})
    assert matched.json()["needs_asset_match"] is False


@pytest.mark.integration
def test_status_change_is_held_until_tasqberry_is_configured_then_sent(
    client: TestClient, enabled, auth_headers: dict, available_asset: Asset, fake: FakeTasqberry, db: Session, monkeypatch
):
    _post(client, _event(assetCode=available_asset.asset_code), "e-40")
    ticket = db.query(AssetTicket).one()
    moved = client.post(f"/api/tickets/{ticket.id}/status", headers=auth_headers,
                        json={"status": "UNDER_DIAGNOSIS", "comment": "Checking the adapter"})
    assert moved.status_code == 200, moved.text
    out = db.query(IntegrationEvent).filter(IntegrationEvent.direction == "OUT").one()
    assert out.status == "HELD"
    assert out.payload["status"] == "IN_PROGRESS"
    assert fake.calls == []

    monkeypatch.setattr(get_settings(), "tasqberry_api_token", "token-abc")
    tasqberry.save_settings(db, {"enabled": True, "base_url": "https://tasqberry.example.com", "status_path": "/api/integrations/am/status"}, "Admin")
    assert tasqberry.reconcile(db) == 1
    assert tasqberry.process_outbound(db) == 1
    call = fake.calls[0]
    assert call["url"] == "https://tasqberry.example.com/api/integrations/am/status"
    assert call["headers"]["Authorization"] == "Bearer token-abc"
    assert call["body"]["externalTicketId"] == "TQ-1001"
    db.expire_all()
    assert db.get(IntegrationEvent, out.id).status == "SENT"


@pytest.mark.integration
def test_failed_updates_retry_then_show_as_failed(
    client: TestClient, enabled, auth_headers: dict, available_asset: Asset, fake: FakeTasqberry, db: Session, monkeypatch
):
    monkeypatch.setattr(get_settings(), "tasqberry_api_token", "token-abc")
    tasqberry.save_settings(db, {"enabled": True, "base_url": "https://tq.example.com", "status_path": "/s", "max_attempts": 2}, "Admin")
    _post(client, _event(assetCode=available_asset.asset_code), "e-50")
    ticket = db.query(AssetTicket).one()
    client.post(f"/api/tickets/{ticket.id}/status", headers=auth_headers, json={"status": "UNDER_DIAGNOSIS"})
    fake.fail = True
    tasqberry.process_outbound(db)
    out = db.query(IntegrationEvent).filter(IntegrationEvent.direction == "OUT").one()
    assert (out.status, out.attempts) == ("QUEUED", 1)
    out.next_attempt_at = core.now_utc() - timedelta(seconds=1)
    db.commit()
    tasqberry.process_outbound(db)
    db.expire_all()
    out = db.get(IntegrationEvent, out.id)
    assert (out.status, out.attempts, out.last_error) == ("FAILED", 2, "HTTP 503")
    failed = client.get("/api/integrations/events?status=FAILED", headers=auth_headers).json()
    assert [e["id"] for e in failed] == [out.id]
    fake.fail = False
    assert client.post(f"/api/integrations/events/{out.id}/retry", headers=auth_headers).json()["status"] == "SENT"


@pytest.mark.integration
def test_changes_that_came_from_tasqberry_are_not_sent_back(
    client: TestClient, enabled, auth_headers: dict, available_asset: Asset, db: Session
):
    _post(client, _event(assetCode=available_asset.asset_code), "e-60")
    ticket = db.query(AssetTicket).one()
    client.post(f"/api/tickets/{ticket.id}/status", headers=auth_headers,
                json={"status": "RESOLVED", "resolution": "Replaced the adapter"})
    before = db.query(IntegrationEvent).filter(IntegrationEvent.direction == "OUT").count()
    reopened = _post(client, _event(event="ticket.status_changed", status="REOPENED"), "e-61")
    assert reopened.status_code == 200, reopened.text
    db.expire_all()
    assert db.get(AssetTicket, ticket.id).status == "UNDER_DIAGNOSIS"
    assert db.query(IntegrationEvent).filter(IntegrationEvent.direction == "OUT").count() == before


@pytest.mark.integration
def test_comments_are_kept_once(client: TestClient, enabled, db: Session):
    _post(client, _event(), "e-70")
    body = {**_event(event="ticket.comment_added"), "comment": {"id": "c-1", "author": "Asha", "body": "Still not working"}}
    _post(client, body, "e-71")
    _post(client, body, "e-72")  # same comment, new delivery id
    comments = db.query(AssetTicketComment).filter(AssetTicketComment.external_comment_id == "c-1").all()
    assert len(comments) == 1


@pytest.mark.integration
def test_settings_are_admin_only_and_never_hold_secrets(client: TestClient, auth_headers: dict, user_with_permissions, fake):
    bad = client.put("/api/integrations/tasqberry/settings", headers=auth_headers,
                     json={"enabled": True, "base_url": "ftp://x", "status_path": "/s"})
    assert bad.status_code == 400
    good = client.put("/api/integrations/tasqberry/settings", headers=auth_headers,
                      json={"enabled": True, "base_url": "https://tq.example.com", "status_path": "/s", "health_path": "/health"})
    assert good.status_code == 200
    assert "webhook_secret" not in good.json() and "api_token" not in good.json()
    assert client.post("/api/integrations/tasqberry/test", headers=auth_headers).json()["ok"] is True
    assert fake.calls[-1]["url"] == "https://tq.example.com/health"

    user_with_permissions(email="tech@test.com", permissions={"tickets": "write"})
    tech = _login_headers(client, "tech@test.com", "UserPass123!")
    assert client.get("/api/integrations/tasqberry/settings", headers=tech).status_code == 403
    assert client.get("/api/integrations/events", headers=tech).status_code == 403
    assert client.get("/api/tickets", headers=tech).status_code == 200

    user_with_permissions(email="viewer@test.com", permissions={"assets": "read"})
    viewer = _login_headers(client, "viewer@test.com", "UserPass123!")
    assert client.get("/api/tickets", headers=viewer).status_code == 403


@pytest.mark.integration
def test_manual_ticket_and_resolution_rules(client: TestClient, auth_headers: dict, available_asset: Asset):
    created = client.post("/api/tickets", headers=auth_headers, json={"title": "Keyboard keys stuck", "asset_id": available_asset.id})
    assert created.status_code == 201
    ticket = created.json()
    no_text = client.post(f"/api/tickets/{ticket['id']}/status", headers=auth_headers, json={"status": "RESOLVED"})
    assert no_text.status_code == 400
    closed = client.post(f"/api/tickets/{ticket['id']}/status", headers=auth_headers, json={"status": "CLOSED"})
    assert closed.status_code == 200
    bad_move = client.post(f"/api/tickets/{ticket['id']}/status", headers=auth_headers, json={"status": "IN_REPAIR"})
    assert bad_move.status_code == 400
