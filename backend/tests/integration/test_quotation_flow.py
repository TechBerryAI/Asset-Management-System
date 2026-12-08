"""Purchases: IT raises the requirement and collects quotations; Operations then Accounts approve
the recommended quotation; IT places the order with the chosen vendor."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.email import EmailOutbox
from app.models.user import User
from app.models.vendor import Vendor
from app.services import notifications
from tests.fixtures.users import _login_headers
from tests.integration.test_vendor_emails import READY, FakeMailServer

pytestmark = pytest.mark.quotation_flow

PASSWORD = "Reader2026Pass!"


@pytest.fixture
def mail(monkeypatch) -> FakeMailServer:
    server = FakeMailServer()
    monkeypatch.setattr(notifications, "send_message", server)
    monkeypatch.setattr(notifications, "smtp_config", lambda db: READY)
    return server


@pytest.fixture
def vendors(db: Session) -> list[Vendor]:
    rows = [
        Vendor(vendor_code=f"VEN-Q{i}", name=name, sales_email=f"sales{i}@vendor.example.com", status="Active")
        for i, name in enumerate(("Alpha Systems", "Beta Traders"), start=1)
    ]
    db.add_all(rows)
    db.commit()
    for row in rows:
        db.refresh(row)
    return rows


@pytest.fixture
def team(client: TestClient, auth_headers: dict) -> dict:
    """IT raises, Operations then Accounts approve (named in the chain below), IT places the order."""
    out: dict = {"ids": {}}
    for key, dept in (("it", "IT Admin"), ("ops", "Operations"), ("acc", "Accounts")):
        made = client.post(
            "/api/users",
            headers=auth_headers,
            json={"email": f"{key}@test.com", "full_name": key.upper(), "password": PASSWORD, "department": dept},
        )
        assert made.status_code == 201, made.text
        out["ids"][key] = made.json()["id"]
        out[key] = _login_headers(client, f"{key}@test.com", PASSWORD)
    out["admin"] = auth_headers
    steps = [
        {"label": "Operations approval", "approver_user_ids": [out["ids"]["ops"]], "time_limit_days": 2},
        {"label": "Accounts approval", "approver_user_ids": [out["ids"]["acc"]], "time_limit_days": 2},
    ]
    rules = [{"request_type": kind, "name": kind.title(), "steps": steps} for kind in ("PROCUREMENT", "DISPOSAL")]
    saved = client.put("/api/approvals/rules", headers=auth_headers, json=rules)
    assert saved.status_code == 200, saved.text
    return out


def _requirement(client: TestClient, headers: dict, vendors: list[Vendor], **extra) -> dict:
    body = {
        "request_type": "PROCUREMENT",
        "title": "Laptops for new joiners",
        "details": "Two engineers join next month",
        "item_description": "Dell Latitude 5450",
        "specifications": "i5, 16 GB, 512 GB SSD",
        "quantity": 2,
        "vendor_ids": [v.id for v in vendors],
        **extra,
    }
    made = client.post("/api/approvals", headers=headers, json=body)
    assert made.status_code == 201, made.text
    return made.json()


def _quote(client, headers, request_id, vendor: Vendor, amount: str, **extra):
    return client.post(
        f"/api/approvals/{request_id}/quotations",
        headers=headers,
        json={"vendor_id": vendor.id, "amount": amount, **extra},
    )


def test_it_raises_quotes_are_approved_by_operations_then_accounts_and_it_places_the_order(
    client: TestClient, team: dict, vendors: list[Vendor], db: Session, mail: FakeMailServer
):
    it, ops, acc = team["it"], team["ops"], team["acc"]
    req = _requirement(client, it, vendors)
    assert req["stage"] == "DRAFT"

    # 1. Quotations are asked for by email; the request is now collecting them.
    asked = client.post(f"/api/approvals/{req['id']}/quotation", headers=it)
    assert asked.status_code == 200, asked.text
    assert asked.json()["stage"] == "QUOTING" and asked.json()["quotation_requested_at"]
    assert sorted(m["to"][0] for m in mail.sent) == ["sales1@vendor.example.com", "sales2@vendor.example.com"]

    # 2. It cannot go for approval without a recommended quotation.
    refused = client.post(f"/api/approvals/{req['id']}/submit", headers=it)
    assert refused.status_code == 400 and "quotation" in refused.json()["detail"]

    # 3. IT records what the vendors sent back; the first is recommended until IT chooses another.
    first = _quote(client, it, req["id"], vendors[0], "125000.00", delivery_days=7, notes="GST extra").json()
    assert first["selected_quotation_id"] == first["quotations"][0]["id"]
    second = _quote(client, it, req["id"], vendors[1], "118000.00", valid_until="2026-12-31").json()
    cheaper = second["quotations"][1]["id"]
    chosen = client.post(f"/api/approvals/{req['id']}/quotations/{cheaper}/select", headers=it).json()
    assert chosen["selected_quotation_id"] == cheaper
    assert [q["selected"] for q in chosen["quotations"]] == [False, True]

    # 4. Submitted: Operations decides first, then Accounts, both on the recommended quotation.
    sent = client.post(f"/api/approvals/{req['id']}/submit", headers=it).json()
    assert sent["stage"] == "AWAITING_APPROVAL"
    assert [s["label"] for s in sent["steps"]] == ["Operations approval", "Accounts approval"]
    assert client.post(f"/api/approvals/{req['id']}/quotations/{cheaper}/select", headers=it).status_code == 400  # locked
    assert client.post(f"/api/approvals/{req['id']}/approve", headers=acc, json={}).status_code == 403
    assert client.post(f"/api/approvals/{req['id']}/approve", headers=ops, json={}).status_code == 200
    approved = client.post(f"/api/approvals/{req['id']}/approve", headers=acc, json={}).json()
    assert approved["status"] == "APPROVED" and approved["stage"] == "ORDER_PENDING"
    assert approved["can_order"] is False  # Accounts approved; the order is IT's to place
    assert client.get(f"/api/approvals/{req['id']}", headers=it).json()["can_order"] is True

    # 5. Nothing is ordered by approving. IT must place the order, with a PO number.
    mail.sent.clear()
    early = client.post(f"/api/approvals/{req['id']}/complete", headers=it, json={})
    assert early.status_code == 400 and "order" in early.json()["detail"]
    assert client.post(f"/api/approvals/{req['id']}/order", headers=ops, json={"order_reference": "PO-1"}).status_code == 403
    ordered = client.post(f"/api/approvals/{req['id']}/order", headers=it, json={"order_reference": "PO-2026-014", "note": "Deliver by 15 Dec"})
    assert ordered.status_code == 200, ordered.text
    body = ordered.json()
    assert body["stage"] == "ORDERED" and body["order_reference"] == "PO-2026-014"
    assert body["order_vendor_name"] == "Beta Traders" and body["can_order"] is False

    # The purchase order went to the chosen vendor only, with the agreed total.
    assert [m["to"][0] for m in mail.sent] == ["sales2@vendor.example.com"]
    assert "PO-2026-014" in mail.sent[0]["subject"]
    assert "118000.00" in mail.sent[0]["body"]
    assert db.query(EmailOutbox).filter(EmailOutbox.template_code == "PURCHASE_ORDER").count() == 1
    again = client.post(f"/api/approvals/{req['id']}/order", headers=it, json={"order_reference": "PO-X"})
    assert again.status_code == 400

    done = client.post(f"/api/approvals/{req['id']}/complete", headers=it, json={"comment": "Received"})
    assert done.status_code == 200 and done.json()["status"] == "COMPLETED"


def test_the_amount_never_changes_the_chain(client: TestClient, team: dict, vendors: list[Vendor]):
    it = team["it"]
    chains = []
    for estimate, quoted in (("1000", "40000.00"), ("1000", "250000.00"), ("9000000", "500.00")):
        req = _requirement(client, it, vendors[:1], estimated_cost=estimate)
        _quote(client, it, req["id"], vendors[0], quoted)
        sent = client.post(f"/api/approvals/{req['id']}/submit", headers=it).json()
        chains.append([s["label"] for s in sent["steps"]])
    assert chains == [["Operations approval", "Accounts approval"]] * 3


def test_only_the_requester_changes_quotations_and_removing_the_chosen_one_clears_it(
    client: TestClient, team: dict, vendors: list[Vendor]
):
    it, ops = team["it"], team["ops"]
    req = _requirement(client, it, vendors)
    quoted = _quote(client, it, req["id"], vendors[0], "100.00").json()
    qid = quoted["quotations"][0]["id"]
    assert _quote(client, ops, req["id"], vendors[1], "90.00").status_code == 403
    assert client.delete(f"/api/approvals/{req['id']}/quotations/{qid}", headers=ops).status_code == 403
    removed = client.delete(f"/api/approvals/{req['id']}/quotations/{qid}", headers=it).json()
    assert removed["quotations"] == [] and removed["selected_quotation_id"] is None
    assert client.post(f"/api/approvals/{req['id']}/quotations/999/select", headers=it).status_code == 404
    # A vendor not on the list can be typed in.
    typed = client.post(f"/api/approvals/{req['id']}/quotations", headers=it, json={"vendor_name": "Local Shop", "amount": "75.50"})
    assert typed.status_code == 201 and typed.json()["quotations"][0]["vendor_name"] == "Local Shop"


def test_a_company_can_switch_the_quotation_step_off(client: TestClient, team: dict, vendors: list[Vendor]):
    admin, it = team["admin"], team["it"]
    switched = client.put(
        "/api/settings/approvals",
        headers=admin,
        json={"require_disposal_approval": False, "reminders_enabled": True, "allow_self_approval": False, "require_quotation": False},
    )
    assert switched.status_code == 200 and switched.json()["require_quotation"] is False
    req = _requirement(client, it, vendors, estimated_cost="5000")
    assert client.post(f"/api/approvals/{req['id']}/submit", headers=it).status_code == 200


def test_the_order_needs_a_po_number_and_an_approved_request(client: TestClient, team: dict, vendors: list[Vendor]):
    it = team["it"]
    req = _requirement(client, it, vendors)
    _quote(client, it, req["id"], vendors[0], "100.00")
    assert client.post(f"/api/approvals/{req['id']}/order", headers=it, json={"order_reference": "PO-1"}).status_code == 400
    assert client.post(f"/api/approvals/{req['id']}/order", headers=it, json={"order_reference": ""}).status_code == 422


def test_a_failed_purchase_order_email_is_reported_only_to_the_it_admin_who_placed_the_order(
    client: TestClient, team: dict, vendors: list[Vendor], db: Session, mail: FakeMailServer
):
    from datetime import timedelta

    it, ops, acc = team["it"], team["ops"], team["acc"]
    req = _requirement(client, it, vendors[:1])
    _quote(client, it, req["id"], vendors[0], "118000.00")
    assert client.post(f"/api/approvals/{req['id']}/submit", headers=it).status_code == 200
    assert client.post(f"/api/approvals/{req['id']}/approve", headers=ops, json={}).status_code == 200
    assert client.post(f"/api/approvals/{req['id']}/approve", headers=acc, json={}).status_code == 200

    mail.fail = True  # the mail server is down when the order is placed
    placed = client.post(f"/api/approvals/{req['id']}/order", headers=it, json={"order_reference": "PO-ALERT-1"})
    assert placed.status_code == 200, placed.text
    po = db.query(EmailOutbox).filter(EmailOutbox.template_code == "PURCHASE_ORDER").one()
    assert po.created_by_user_id == team["ids"]["it"]
    for _ in range(3):
        db.query(EmailOutbox).filter(EmailOutbox.status == "QUEUED").update({EmailOutbox.next_attempt_at: notifications.now_utc() - timedelta(seconds=1)})
        db.commit()
        notifications.process_due(db)
    db.expire_all()
    assert db.get(EmailOutbox, po.id).status == "FAILED"
    alert = db.query(EmailOutbox).filter(EmailOutbox.kind == "ALERT").one()
    assert alert.to_addrs == "it@test.com" and alert.subject == "Purchase Order Email Failed"
    assert "PO-ALERT-1" in alert.body and vendors[0].name in alert.body
    # Not the approvers, not the vendor, not the other IT users.
    assert alert.to_addrs not in (vendors[0].sales_email, "ops@test.com", "acc@test.com")
