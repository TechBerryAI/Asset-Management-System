"""Approval workflow (plan item 9). No real email is sent: the mail sender is replaced."""

from __future__ import annotations

import io
from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.approval import ApprovalStep
from app.models.asset import Asset
from app.models.audit_log import AuditLog
from app.models.email import EmailOutbox
from app.models.user import User
from app.services import approvals, notifications
from tests.fixtures.users import _login_headers

PASSWORD = "UserPass123!"


@pytest.fixture(autouse=True)
def no_real_mail(monkeypatch):
    sent: list[dict] = []
    monkeypatch.setattr(notifications, "send_message", lambda config, **kw: sent.append(kw))
    return sent


@pytest.fixture
def people(client: TestClient, user_with_permissions, auth_headers) -> dict:
    """Requester (can raise requests), three approvers and a backup, each signed in."""
    out = {}
    for key, perms in {
        "requester": {"approvals": "write", "assets": "write"},
        "it_manager": {"approvals": "write"},
        "finance": {"approvals": "write"},
        "manager": {},
        "backup": {"approvals": "write"},
        "outsider": {"assets": "read"},
    }.items():
        # Only the IT Admin department raises a Procurement request.
        user = user_with_permissions(email=f"{key}@test.com", permissions=perms, department="IT Admin" if key == "requester" else None)
        out[key] = {"user": user, "headers": _login_headers(client, f"{key}@test.com", PASSWORD)}
    out["admin"] = {"headers": auth_headers}
    return out


def _rules(client: TestClient, people: dict, *, stages: int = 1) -> list[dict]:
    """The chains an Admin would save: one per kind of request, named approvers, the same for any amount."""
    ids = {k: v["user"].id for k, v in people.items() if "user" in v}

    def step(label, *who, days=2):
        return {"label": label, "approver_user_ids": [ids[w] for w in who], "time_limit_days": days}

    purchase = [step("IT Manager", "it_manager", "backup")] + ([step("Finance", "finance")] if stages == 2 else [])
    rules = [
        {"request_type": "PROCUREMENT", "name": "Purchase", "steps": purchase},
        {"request_type": "OTHER", "name": "Other", "steps": [step("IT Manager", "it_manager")]},
        {"request_type": "DISPOSAL", "name": "Disposal", "steps": [step("IT Manager", "it_manager"), step("Finance", "finance")]},
    ]
    response = client.put("/api/approvals/rules", headers=people["admin"]["headers"], json=rules)
    assert response.status_code == 200, response.text
    return response.json()


def _purchase(client, people, cost: str, submit: bool = True, **extra):
    body = {
        "request_type": "PROCUREMENT",
        "title": "Laptops for new joiners",
        "details": "Three engineers join on 1 December",
        "item_description": "Dell Latitude 5450",
        "quantity": 3,
        "estimated_cost": cost,
        "submit": submit,
        **extra,
    }
    response = client.post("/api/approvals", headers=people["requester"]["headers"], json=body)
    assert response.status_code == 201, response.text
    return response.json()


def _act(client, people, who, request_id, action="approve", comment=None):
    return client.post(
        f"/api/approvals/{request_id}/{action}", headers=people[who]["headers"], json={"comment": comment}
    )


@pytest.mark.integration
def test_nothing_is_assumed_until_an_admin_names_the_approvers(client: TestClient, people):
    assert client.get("/api/approvals/rules", headers=people["requester"]["headers"]).json() == []
    req = client.post(
        "/api/approvals",
        headers=people["requester"]["headers"],
        json={"request_type": "PROCUREMENT", "title": "Laptops for new joiners", "details": "Three engineers join", "item_description": "Dell Latitude", "quantity": 3, "estimated_cost": "90000"},
    ).json()
    refused = client.post(f"/api/approvals/{req['id']}/submit", headers=people["requester"]["headers"])
    assert refused.status_code == 409
    assert "No approval chain is set up" in refused.json()["detail"] and "Settings" in refused.json()["detail"]
    saved = _rules(client, people)
    assert all(r["id"] for r in saved)
    assert client.put("/api/approvals/rules", headers=people["requester"]["headers"], json=[]).status_code == 403
    assert client.post(f"/api/approvals/{req['id']}/submit", headers=people["requester"]["headers"]).status_code == 200


@pytest.mark.integration
def test_a_chain_needs_named_approvers_with_access_and_ignores_amounts(client: TestClient, people):
    ids = {k: v["user"].id for k, v in people.items() if "user" in v}
    admin = people["admin"]["headers"]
    base = {"request_type": "PROCUREMENT", "name": "Purchase", "steps": [{"label": "IT", "approver_user_ids": [ids["it_manager"]]}]}

    def put(rule):
        return client.put("/api/approvals/rules", headers=admin, json=[rule])

    assert put({**base, "min_amount": "500"}).status_code == 422  # no amount ranges
    assert put({**base, "department": "Accounts"}).status_code == 422  # one chain for every requester
    assert put({**base, "steps": [{"label": "IT", "approver_user_ids": [ids["it_manager"]], "backup_user_ids": [ids["backup"]]}]}).status_code == 422
    assert put({**base, "steps": [{"label": "IT", "approver_user_ids": []}]}).status_code == 422  # someone must be named
    no_access = put({**base, "steps": [{"label": "IT", "approver_user_ids": [ids["outsider"]]}]})
    assert no_access.status_code == 400 and "cannot approve requests yet" in no_access.json()["detail"]
    twice = client.put("/api/approvals/rules", headers=admin, json=[base, {**base, "name": "Second"}])
    assert twice.status_code == 400 and "Only one active chain" in twice.json()["detail"]
    assert put(base).status_code == 200


@pytest.mark.integration
def test_a_one_stage_chain_approves_and_tells_everyone(client: TestClient, people, db: Session):
    _rules(client, people)
    req = _purchase(client, people, "15000")
    assert req["status"] == "PENDING"
    assert [s["label"] for s in req["steps"]] == ["IT Manager"]
    assert req["reference_no"] == f"AM-APR-{req['id']:05d}"

    waiting = client.get("/api/approvals/waiting", headers=people["it_manager"]["headers"]).json()
    assert [w["id"] for w in waiting] == [req["id"]]
    assert client.get("/api/approvals/waiting/count", headers=people["it_manager"]["headers"]).json() == {"count": 1}

    done = _act(client, people, "it_manager", req["id"]).json()
    assert done["status"] == "APPROVED"
    actions = [r.action for r in db.query(AuditLog).filter(AuditLog.entity_type == "approval").order_by(AuditLog.id)]
    assert actions[:3] == ["APPROVAL_CREATED", "APPROVAL_SUBMITTED", "APPROVAL_APPROVED"]
    # The approver was told; the requester heard the decision. Nothing was sent for real.
    subjects = [e.subject for e in db.query(EmailOutbox).order_by(EmailOutbox.id)]
    assert any("Approval needed" in s for s in subjects)
    assert any("was approved" in s for s in subjects)


@pytest.mark.integration
def test_multi_level_approval_runs_in_order(client: TestClient, people):
    _rules(client, people, stages=2)
    req = _purchase(client, people, "50000")
    assert [s["label"] for s in req["steps"]] == ["IT Manager", "Finance"]
    early = _act(client, people, "finance", req["id"])
    assert early.status_code == 403  # Finance waits for IT
    middle = _act(client, people, "it_manager", req["id"]).json()
    assert (middle["status"], middle["current_step_label"]) == ("PENDING", "Finance")
    final = _act(client, people, "finance", req["id"], comment="Budget available").json()
    assert final["status"] == "APPROVED"
    assert [s["status"] for s in final["steps"]] == ["APPROVED", "APPROVED"]
    assert final["steps"][1]["comment"] == "Budget available"


@pytest.mark.integration
def test_nobody_approves_their_own_request_unless_an_admin_allows_it(client: TestClient, people, db: Session):
    ids = {k: v["user"].id for k, v in people.items() if "user" in v}
    rules = _rules(client, people)
    small = next(r for r in rules if r["name"] == "Purchase")
    small["steps"][0]["approver_user_ids"] = [ids["requester"]]
    client.put("/api/approvals/rules", headers=people["admin"]["headers"], json=rules)
    req = _purchase(client, people, "1000")
    refused = _act(client, people, "requester", req["id"])
    assert refused.status_code == 403
    assert "your own request" in refused.json()["detail"]

    client.put(
        "/api/settings/approvals",
        headers=people["admin"]["headers"],
        json={"require_disposal_approval": True, "reminders_enabled": True, "allow_self_approval": True},
    )
    allowed = _act(client, people, "requester", req["id"])
    assert allowed.status_code == 200, allowed.text
    assert allowed.json()["status"] == "APPROVED"


@pytest.mark.integration
def test_people_outside_the_chain_cannot_act_or_see(client: TestClient, people):
    _rules(client, people)
    req = _purchase(client, people, "1000")
    assert _act(client, people, "outsider", req["id"]).status_code == 403
    assert _act(client, people, "finance", req["id"]).status_code == 403
    assert client.get(f"/api/approvals/{req['id']}", headers=people["outsider"]["headers"]).status_code == 403
    assert client.get("/api/approvals", headers=people["outsider"]["headers"]).status_code == 403
    assert client.post("/api/approvals", headers=people["outsider"]["headers"], json={
        "request_type": "OTHER", "title": "Something", "details": "x"}).status_code == 403


@pytest.mark.integration
def test_reject_needs_a_comment_and_stops_the_request(client: TestClient, people):
    _rules(client, people, stages=2)
    req = _purchase(client, people, "50000")
    no_reason = _act(client, people, "it_manager", req["id"], "reject")
    assert no_reason.status_code == 400 and "reason for rejecting" in no_reason.json()["detail"]
    rejected = _act(client, people, "it_manager", req["id"], "reject", "Use the spare stock").json()
    assert rejected["status"] == "REJECTED"
    assert [s["status"] for s in rejected["steps"]] == ["REJECTED", "CANCELLED"]
    assert _act(client, people, "finance", req["id"]).status_code == 400
    assert client.post(f"/api/approvals/{req['id']}/submit", headers=people["requester"]["headers"]).status_code == 400


@pytest.mark.integration
def test_sent_back_request_is_edited_and_resubmitted_with_history_kept(client: TestClient, people):
    _rules(client, people)
    req = _purchase(client, people, "15000")
    sent_back = _act(client, people, "it_manager", req["id"], "send-back", "Add the model number").json()
    assert sent_back["status"] == "SENT_BACK"
    assert sent_back["can_edit"] is False  # the approver cannot edit it
    edited = client.put(
        f"/api/approvals/{req['id']}",
        headers=people["requester"]["headers"],
        json={"item_description": "Dell Latitude 5450, i7, 16 GB"},
    )
    assert edited.status_code == 200, edited.text
    again = client.post(f"/api/approvals/{req['id']}/submit", headers=people["requester"]["headers"]).json()
    assert again["status"] == "PENDING"
    assert [(s["round"], s["status"]) for s in again["steps"]] == [(1, "SENT_BACK"), (2, "PENDING")]


@pytest.mark.integration
def test_double_approval_and_double_submission_are_refused(client: TestClient, people):
    _rules(client, people, stages=2)
    req = _purchase(client, people, "50000")
    assert _act(client, people, "it_manager", req["id"]).status_code == 200
    second = _act(client, people, "it_manager", req["id"])
    assert second.status_code == 409  # the step was already decided, and the second person is told by whom
    assert "already approved by" in second.json()["detail"]
    assert client.post(f"/api/approvals/{req['id']}/submit", headers=people["requester"]["headers"]).status_code == 400


@pytest.mark.integration
def test_approved_request_is_locked_and_cancel_needs_a_reason(client: TestClient, people):
    _rules(client, people)
    req = _purchase(client, people, "1000")
    no_reason = client.post(f"/api/approvals/{req['id']}/cancel", headers=people["requester"]["headers"], json={})
    assert no_reason.status_code == 400
    _act(client, people, "it_manager", req["id"])
    locked = client.put(f"/api/approvals/{req['id']}", headers=people["requester"]["headers"], json={"quantity": 9})
    assert locked.status_code == 400
    assert "locked" in locked.json()["detail"]
    other = _purchase(client, people, "1000")
    cancelled = client.post(
        f"/api/approvals/{other['id']}/cancel", headers=people["requester"]["headers"], json={"comment": "Not needed"}
    ).json()
    assert cancelled["status"] == "CANCELLED"
    assert _act(client, people, "it_manager", other["id"]).status_code == 400


@pytest.mark.integration
@pytest.mark.approval_rules
def test_disposal_is_blocked_until_the_chain_approves(
    client: TestClient, people, available_asset: Asset, db: Session
):
    _rules(client, people)
    # Disposal approval is off by default (IT disposes directly); an Admin can switch it on.
    switched = client.put(
        "/api/settings/approvals",
        headers=people["admin"]["headers"],
        json={"require_disposal_approval": True, "reminders_enabled": True, "allow_self_approval": False},
    )
    assert switched.status_code == 200, switched.text
    dump = {"asset_id": available_asset.id, "dump_date": date.today().isoformat(), "reason": "Beyond repair"}
    blocked = client.post("/api/dump", headers=people["admin"]["headers"], json=dump)
    assert blocked.status_code == 400
    assert "approved disposal request" in blocked.json()["detail"]

    req = client.post(
        "/api/approvals",
        headers=people["requester"]["headers"],
        json={"request_type": "DISPOSAL", "title": "Dispose broken laptop", "details": "Motherboard failed",
              "asset_id": available_asset.id, "submit": True},
    ).json()
    duplicate = client.post(
        "/api/approvals",
        headers=people["requester"]["headers"],
        json={"request_type": "DISPOSAL", "title": "Again", "details": "Same asset",
              "asset_id": available_asset.id, "submit": True},
    )
    assert duplicate.status_code == 400
    assert client.post("/api/dump", headers=people["admin"]["headers"], json=dump).status_code == 400  # pending

    _act(client, people, "it_manager", req["id"])
    _act(client, people, "finance", req["id"])
    done = client.post("/api/dump", headers=people["admin"]["headers"], json=dump)
    assert done.status_code == 200, done.text
    final = client.get(f"/api/approvals/{req['id']}", headers=people["requester"]["headers"]).json()
    assert final["status"] == "COMPLETED"


@pytest.mark.integration
def test_overdue_step_tells_the_requester_once_and_the_backup_could_already_act(client: TestClient, people, db: Session):
    _rules(client, people)
    req = _purchase(client, people, "1000")
    step = db.query(ApprovalStep).filter(ApprovalStep.request_id == req["id"]).one()
    step.due_at = approvals.now_utc() - timedelta(hours=1)
    db.commit()
    assert approvals.process_due_steps(db) == 1
    assert approvals.process_due_steps(db) == 0  # told once
    db.expire_all()
    assert db.get(ApprovalStep, step.id).reminded_at is not None
    told = db.query(EmailOutbox).filter(EmailOutbox.subject.like("%Still waiting for approval%")).one()
    assert told.to_addrs == "requester@test.com"
    assert _act(client, people, "backup", req["id"]).json()["status"] == "APPROVED"


@pytest.mark.integration
def test_reminders_can_be_switched_off(client: TestClient, people, db: Session):
    _rules(client, people)
    client.put(
        "/api/settings/approvals",
        headers=people["admin"]["headers"],
        json={"require_disposal_approval": True, "reminders_enabled": False, "allow_self_approval": False, "require_quotation": False},
    )
    req = _purchase(client, people, "1000")
    step = db.query(ApprovalStep).filter(ApprovalStep.request_id == req["id"]).one()
    step.due_at = approvals.now_utc() - timedelta(days=5)
    db.commit()
    assert approvals.process_due_steps(db) == 0


@pytest.mark.integration
def test_supporting_documents_follow_the_request_access(client: TestClient, people):
    _rules(client, people)
    req = _purchase(client, people, "1000", submit=False)
    pdf = io.BytesIO(b"%PDF-1.4\n% quote\n")
    uploaded = client.post(
        f"/api/approvals/{req['id']}/documents",
        headers=people["requester"]["headers"],
        files={"file": ("quote.pdf", pdf, "application/pdf")},
    )
    assert uploaded.status_code == 201, uploaded.text
    doc = uploaded.json()["documents"][0]
    not_pdf = client.post(
        f"/api/approvals/{req['id']}/documents",
        headers=people["requester"]["headers"],
        files={"file": ("x.pdf", io.BytesIO(b"hello"), "application/pdf")},
    )
    assert not_pdf.status_code == 400
    client.post(f"/api/approvals/{req['id']}/submit", headers=people["requester"]["headers"])
    path = f"/api/approvals/{req['id']}/documents/{doc['id']}"
    assert client.get(path, headers=people["it_manager"]["headers"]).status_code == 200
    assert client.get(path, headers=people["outsider"]["headers"]).status_code == 403
    late = client.post(
        f"/api/approvals/{req['id']}/documents",
        headers=people["requester"]["headers"],
        files={"file": ("late.pdf", io.BytesIO(b"%PDF-1.4"), "application/pdf")},
    )
    assert late.status_code == 400


@pytest.mark.integration
def test_other_requests_need_a_reason(client: TestClient, people):
    no_reason = client.post(
        "/api/approvals",
        headers=people["requester"]["headers"],
        json={"request_type": "OTHER", "title": "Move projector to Pune", "submit": True},
    )
    assert no_reason.status_code == 400
    assert "reason" in no_reason.json()["detail"]


# Final QA: requests raised for an asset, due dates in working days.


def _asset_request(client, people, asset, request_type, title):
    response = client.post(
        "/api/approvals",
        headers=people["requester"]["headers"],
        json={"request_type": request_type, "title": title, "details": "Raised from the asset page", "asset_id": asset.id, "submit": True},
    )
    assert response.status_code == 201, response.text
    return response.json()


@pytest.mark.integration
def test_a_request_raised_for_an_asset_runs_its_chain_and_is_listed_for_that_asset(
    client: TestClient, people, available_asset: Asset, db: Session
):
    _rules(client, people)
    req = _asset_request(client, people, available_asset, "OTHER", "Check failing laptop")
    assert (req["status"], req["current_step_label"], req["asset_id"]) == ("PENDING", "IT Manager", available_asset.id)
    assert req["steps"][0]["due_at"] is not None

    approved = _act(client, people, "it_manager", req["id"], comment="Use the spare unit")
    assert approved.status_code == 200, approved.text
    body = approved.json()
    assert body["status"] == "APPROVED"
    assert (body["steps"][0]["status"], body["steps"][0]["comment"]) == ("APPROVED", "Use the spare unit")
    assert body["steps"][0]["acted_by_name"] == people["it_manager"]["user"].full_name

    rows = client.get(f"/api/approvals?asset_id={available_asset.id}", headers=people["admin"]["headers"]).json()
    assert [r["reference_no"] for r in rows] == [body["reference_no"]]
    actions = {a for (a,) in db.query(AuditLog.action).filter(AuditLog.reference_no == body["reference_no"])}
    assert len(actions) >= 2, actions


@pytest.mark.integration
def test_a_rejected_request_keeps_the_reason_for_the_requester(client: TestClient, people, available_asset: Asset):
    _rules(client, people)
    req = _asset_request(client, people, available_asset, "OTHER", "Check failing laptop")
    rejected = _act(client, people, "it_manager", req["id"], "reject", "Repair it first").json()
    assert rejected["status"] == "REJECTED"
    mine = client.get("/api/approvals/mine", headers=people["requester"]["headers"]).json()
    row = next(r for r in mine if r["id"] == req["id"])
    assert row["status"] == "REJECTED"
    assert [s["comment"] for s in row["steps"] if s["status"] == "REJECTED"] == ["Repair it first"]


def test_due_dates_count_working_days_only():
    friday = datetime(2026, 11, 27, 10, 0, tzinfo=approvals.IST)
    assert friday.weekday() == 4
    due = approvals.add_working_days(friday, 2).astimezone(approvals.IST)
    assert (due.date(), due.hour) == (date(2026, 12, 1), 10)  # Monday and Tuesday; the weekend is skipped
    assert approvals.add_working_days(friday, 0) == friday.astimezone(timezone.utc)


@pytest.mark.integration
def test_a_replacement_needs_no_approval_so_it_cannot_be_raised_or_given_a_chain(client: TestClient, people, available_asset: Asset):
    refused = client.post(
        "/api/approvals",
        headers=people["requester"]["headers"],
        json={"request_type": "REPLACEMENT", "title": "Replace laptop", "details": "Broken", "asset_id": available_asset.id},
    )
    assert refused.status_code == 400 and "needs no approval" in refused.json()["detail"]
    assert "Procurement" in refused.json()["detail"]  # buying the new item is a purchase request
    ids = {k: v["user"].id for k, v in people.items() if "user" in v}
    rule = {"request_type": "REPLACEMENT", "name": "Replacement", "steps": [{"label": "IT", "approver_user_ids": [ids["it_manager"]]}]}
    no_rule = client.put("/api/approvals/rules", headers=people["admin"]["headers"], json=[rule])
    assert no_rule.status_code == 400 and "needs no approval" in no_rule.json()["detail"]


@pytest.mark.integration
def test_procurement_audit_records_the_change_the_quotation_and_the_decision(client: TestClient, people, db: Session):
    _rules(client, people)
    draft = _purchase(client, people, "90000", submit=False)
    edited = client.put(
        f"/api/approvals/{draft['id']}",
        headers=people["requester"]["headers"],
        json={"title": "Laptops for the design team"},
    )
    assert edited.status_code == 200, edited.text
    db.expire_all()
    edit_row = db.query(AuditLog).filter(AuditLog.action == "APPROVAL_EDITED", AuditLog.entity_id == draft["id"]).one()
    title = next(change for change in edit_row.changes if change["field"] == "title")
    assert title["old"] == "Laptops for new joiners"
    assert title["new"] == "Laptops for the design team"
    requester = people["requester"]["user"]
    assert edit_row.actor_user_id == requester.id
    assert edit_row.actor_email == requester.email
    assert edit_row.source == "web"

    quoted = client.post(
        f"/api/approvals/{draft['id']}/quotations",
        headers=people["requester"]["headers"],
        json={"vendor_name": "Dell", "amount": "250000"},
    )
    assert quoted.status_code == 201, quoted.text
    quote_row = db.query(AuditLog).filter(AuditLog.action == "QUOTATION_RECORDED", AuditLog.entity_id == draft["id"]).one()
    amount = next(change for change in quote_row.changes if change["field"] == "amount")
    assert amount["old"] is None and amount["new"] == "250000"
    assert next(change for change in quote_row.changes if change["field"] == "vendor_name")["new"] == "Dell"

    submitted = client.post(f"/api/approvals/{draft['id']}/submit", headers=people["requester"]["headers"])
    assert submitted.status_code == 200, submitted.text
    approved = _act(client, people, "it_manager", draft["id"], comment="Approved for the team")
    assert approved.status_code == 200, approved.text
    approved_row = db.query(AuditLog).filter(AuditLog.action == "APPROVAL_APPROVED", AuditLog.entity_id == draft["id"]).one()
    assert approved_row.reason == "Approved for the team"
    assert approved_row.actor_email == people["it_manager"]["user"].email

    ordered = client.post(
        f"/api/approvals/{draft['id']}/order",
        headers=people["requester"]["headers"],
        json={"order_reference": "PO-100"},
    )
    assert ordered.status_code == 200, ordered.text
    order_row = db.query(AuditLog).filter(AuditLog.action == "ORDER_PLACED", AuditLog.entity_id == draft["id"]).one()
    reference = next(change for change in order_row.changes if change["field"] == "order_reference")
    assert reference["old"] is None and reference["new"] == "PO-100"
    assert order_row.actor_user_id == requester.id

    other = _purchase(client, people, "1000")
    rejected = _act(client, people, "it_manager", other["id"], "reject", "Not needed")
    assert rejected.status_code == 200, rejected.text
    reject_row = db.query(AuditLog).filter(AuditLog.action == "APPROVAL_REJECTED", AuditLog.entity_id == other["id"]).one()
    assert reject_row.reason == "Not needed"

    third = _purchase(client, people, "2000")
    sent_back = _act(client, people, "it_manager", third["id"], "send-back", "Need a better quote")
    assert sent_back.status_code == 200, sent_back.text
    back = db.query(AuditLog).filter(AuditLog.action == "APPROVAL_SENT_BACK", AuditLog.entity_id == third["id"]).one()
    assert back.reason == "Need a better quote"
    assert back.actor_email == people["it_manager"]["user"].email


def _selected(changes: list[dict], field: str) -> dict:
    return next(change for change in changes if change["entity"] == "selected_quotation" and change["field"] == field)


@pytest.mark.integration
def test_selecting_and_clearing_a_quotation_records_the_previous_choice(client: TestClient, people, db: Session):
    _rules(client, people)
    draft = _purchase(client, people, "90000", submit=False)
    first = client.post(
        f"/api/approvals/{draft['id']}/quotations",
        headers=people["requester"]["headers"],
        json={"vendor_name": "Dell", "amount": "250000"},
    )
    assert first.status_code == 201, first.text
    db.expire_all()
    recorded = db.query(AuditLog).filter(AuditLog.action == "QUOTATION_RECORDED", AuditLog.entity_id == draft["id"]).one()
    assert _selected(recorded.changes, "vendor_name")["old"] is None
    assert _selected(recorded.changes, "vendor_name")["new"] == "Dell"
    assert _selected(recorded.changes, "amount")["old"] is None
    assert _selected(recorded.changes, "amount")["new"] == "250000"
    assert _selected(recorded.changes, "currency")["new"] == "INR"

    second = client.post(
        f"/api/approvals/{draft['id']}/quotations",
        headers=people["requester"]["headers"],
        json={"vendor_name": "HP", "amount": "240000"},
    )
    assert second.status_code == 201, second.text
    db.expire_all()
    added = db.query(AuditLog).filter(AuditLog.action == "QUOTATION_RECORDED", AuditLog.entity_id == draft["id"]).order_by(AuditLog.id).all()
    assert len(added) == 2
    assert not any(change["entity"] == "selected_quotation" for change in added[1].changes)

    chosen = second.json()["quotations"][-1]
    selected = client.post(
        f"/api/approvals/{draft['id']}/quotations/{chosen['id']}/select",
        headers=people["requester"]["headers"],
    )
    assert selected.status_code == 200, selected.text
    db.expire_all()
    pick = db.query(AuditLog).filter(AuditLog.action == "QUOTATION_SELECTED", AuditLog.entity_id == draft["id"]).one()
    assert _selected(pick.changes, "vendor_name")["old"] == "Dell"
    assert _selected(pick.changes, "vendor_name")["new"] == "HP"
    assert _selected(pick.changes, "amount")["old"] == "250000"
    assert _selected(pick.changes, "amount")["new"] == "240000"
    assert not any(change["field"] == "currency" and change["entity"] == "selected_quotation" for change in pick.changes)

    removed = client.delete(
        f"/api/approvals/{draft['id']}/quotations/{chosen['id']}",
        headers=people["requester"]["headers"],
    )
    assert removed.status_code == 200, removed.text
    db.expire_all()
    cleared = db.query(AuditLog).filter(AuditLog.action == "QUOTATION_REMOVED", AuditLog.entity_id == draft["id"]).one()
    assert _selected(cleared.changes, "vendor_name")["old"] == "HP"
    assert _selected(cleared.changes, "vendor_name")["new"] is None
    assert _selected(cleared.changes, "amount")["old"] == "240000"
    assert _selected(cleared.changes, "amount")["new"] is None
    quote_name = next(change for change in cleared.changes if change["entity"] == "quotation" and change["field"] == "vendor_name")
    assert quote_name["old"] == "HP" and quote_name["new"] is None
