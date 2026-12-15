"""Procurement permissions and visibility: the final rules after the Task 9 verification.

- Admin-role accounts and the IT Admin department raise a Procurement request, place the order and complete it.
  Nothing the browser sends is looked at.
- A Procurement request is visible to its requester, the IT Admin department, an Admin and the people named on the
  chain it was sent with (any stage: Operations, Accounts or HR). Being in a department is not enough.
- Seeing a request never lets anyone decide or change it: that is checked stage by stage, and the first valid
  response at the active stage wins.

No real email is sent: the mail sender is replaced.
"""

from __future__ import annotations

import io

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.approval import ApprovalRequest
from app.models.email import EmailOutbox
from app.models.user import User
from app.services import approvals, notifications
from tests.fixtures.users import _login_headers

# quotation_flow: run with the production rule (vendor quotations first), as the purchase flow does.
pytestmark = [pytest.mark.integration, pytest.mark.quotation_flow]

PASSWORD = "Reader2026Pass!"
PEOPLE = {
    "it": "IT Admin",
    "it2": "IT Admin",
    "ops": "Operations",  # named on the Operations stage
    "ops_other": "Operations",  # same department, not named anywhere
    "acc": "Accounts",  # named on the Accounts stage
    "acc_other": "Accounts",
    "hr": "HR",  # named only where a test configures an HR stage
    "hr_other": "HR",
}
# Has Approvals write, but no department at all.
NO_DEPARTMENT = "nodept"
NOT_IT_ADMIN = [*(k for k in PEOPLE if not k.startswith("it")), NO_DEPARTMENT]
# Under the default chain (Operations: ops, Accounts: acc):
CAN_SEE = ["it", "it2", "ops", "acc", "admin"]
CANNOT_SEE = ["ops_other", "acc_other", "hr", "hr_other", NO_DEPARTMENT]


@pytest.fixture(autouse=True)
def no_real_mail(monkeypatch):
    sent: list[dict] = []
    monkeypatch.setattr(notifications, "send_message", lambda config, **kw: sent.append(kw))
    return sent


@pytest.fixture
def staff(client: TestClient, auth_headers: dict, user_with_permissions) -> dict:
    """Everyone signed in. staff[key] is the request headers; staff['ids'][key] the user id.

    The default chain is installed: Operations (ops) then Accounts (acc)."""
    out: dict = {"admin": auth_headers, "ids": {}}
    for key, department in PEOPLE.items():
        made = client.post(
            "/api/users",
            headers=auth_headers,
            json={"email": f"{key}@test.com", "full_name": key.upper(), "password": PASSWORD, "department": department},
        )
        assert made.status_code == 201, made.text
        out["ids"][key] = made.json()["id"]
        out[key] = _login_headers(client, f"{key}@test.com", PASSWORD)
    nodept = user_with_permissions(email=f"{NO_DEPARTMENT}@test.com", permissions={"approvals": "write"})
    out["ids"][NO_DEPARTMENT] = nodept.id
    out[NO_DEPARTMENT] = _login_headers(client, f"{NO_DEPARTMENT}@test.com", "UserPass123!")
    _chain(client, out, ("Operations approval", ["ops"]), ("Accounts approval", ["acc"]))
    return out


def _chain(client: TestClient, staff: dict, *stages) -> None:
    steps = [
        {"label": label, "approver_user_ids": [staff["ids"][k] for k in keys], "time_limit_days": 2} for label, keys in stages
    ]
    saved = client.put(
        "/api/approvals/rules",
        headers=staff["admin"],
        json=[{"request_type": "PROCUREMENT", "name": "Procurement", "steps": steps}],
    )
    assert saved.status_code == 200, saved.text


BODY = {
    "request_type": "PROCUREMENT",
    "title": "Laptops for new joiners",
    "details": "Three engineers join on 1 December",
    "item_description": "Dell Latitude 5450",
    "quantity": 3,
}


def _raise(client: TestClient, headers: dict | None, **extra):
    return client.post("/api/approvals", headers=headers or {}, json={**BODY, **extra})


def _draft(client: TestClient, staff: dict, *, with_document: bool = False) -> dict:
    made = _raise(client, staff["it"])
    assert made.status_code == 201, made.text
    req = made.json()
    if with_document:
        uploaded = client.post(
            f"/api/approvals/{req['id']}/documents",
            headers=staff["it"],
            files={"file": ("quote.pdf", io.BytesIO(b"%PDF-1.4\n% quote\n"), "application/pdf")},
        )
        assert uploaded.status_code == 201, uploaded.text
    return req


def _sent(client: TestClient, staff: dict, *, with_document: bool = False) -> dict:
    req = _draft(client, staff, with_document=with_document)
    quoted = client.post(f"/api/approvals/{req['id']}/quotations", headers=staff["it"], json={"vendor_name": "Local Shop", "amount": "50000"})
    assert quoted.status_code == 201, quoted.text
    sent = client.post(f"/api/approvals/{req['id']}/submit", headers=staff["it"])
    assert sent.status_code == 200, sent.text
    return sent.json()


def _decide(client: TestClient, staff: dict, who: str, request_id: int, action: str = "approve", comment: str = "Noted"):
    return client.post(f"/api/approvals/{request_id}/{action}", headers=staff[who], json={"comment": comment})


def _approved(client: TestClient, staff: dict) -> dict:
    req = _sent(client, staff)
    assert _decide(client, staff, "ops", req["id"]).status_code == 200
    final = _decide(client, staff, "acc", req["id"])
    assert final.status_code == 200 and final.json()["status"] == "APPROVED"
    return final.json()


def _ordered(client: TestClient, staff: dict) -> dict:
    req = _approved(client, staff)
    placed = client.post(f"/api/approvals/{req['id']}/order", headers=staff["it"], json={"order_reference": "PO-2026-001"})
    assert placed.status_code == 200, placed.text
    return placed.json()


def _status(client: TestClient, staff: dict, request_id: int) -> str:
    return client.get(f"/api/approvals/{request_id}", headers=staff["it"]).json()["status"]


# ------------------------------------------------------------------ 1. raising a request


@pytest.mark.parametrize("who", NOT_IT_ADMIN)
def test_nobody_outside_admin_or_it_admin_can_raise_a_procurement_request(client: TestClient, staff, db: Session, who: str):
    before = db.query(ApprovalRequest).count()
    refused = _raise(client, staff[who])
    assert refused.status_code == 403, refused.text
    assert "Admin or IT Admin" in refused.json()["detail"]
    assert _raise(client, staff[who], submit=True).status_code == 403  # not even when sent in the same call
    assert _raise(client, staff[who], request_type="procurement").status_code == 403  # the spelling changes nothing
    assert db.query(ApprovalRequest).count() == before


@pytest.mark.parametrize("who", ["it", "it2", "admin"])
def test_an_admin_or_it_admin_user_can_raise_a_procurement_request(client: TestClient, staff, who: str):
    made = _raise(client, staff[who])
    assert made.status_code == 201, made.text
    assert made.json()["status"] == "DRAFT"
    if who != "admin":
        assert made.json()["requested_by_user_id"] == staff["ids"][who]


def test_an_unauthenticated_call_cannot_raise_a_procurement_request(client: TestClient, staff):
    assert _raise(client, None).status_code == 401


def test_a_deactivated_it_admin_user_is_refused(client: TestClient, staff, db: Session):
    db.get(User, staff["ids"]["it2"]).is_active = False
    db.commit()
    assert _raise(client, staff["it2"]).status_code == 401


def test_it_admin_still_needs_write_access_to_approvals(client: TestClient, staff, user_with_permissions):
    user_with_permissions(email="itread@test.com", permissions={"approvals": "read"}, department="IT Admin")
    headers = _login_headers(client, "itread@test.com", "UserPass123!")
    assert _raise(client, headers).status_code == 403  # the module permission is a separate, existing rule


def test_the_service_refuses_too_not_only_the_route(client: TestClient, staff, db: Session):
    ops = db.get(User, staff["ids"]["ops"])
    with pytest.raises(HTTPException) as refused:
        approvals.create_request(db, {"request_type": "PROCUREMENT", "title": "Laptops"}, ops)
    assert refused.value.status_code == 403
    with pytest.raises(HTTPException) as lower:
        approvals.create_request(db, {"request_type": "procurement", "title": "Laptops"}, ops)
    assert lower.value.status_code == 403
    assert db.query(ApprovalRequest).count() == 0


def test_a_draft_cannot_be_sent_by_someone_who_left_the_it_admin_department(client: TestClient, staff, db: Session):
    draft = _draft(client, staff)
    client.post(f"/api/approvals/{draft['id']}/quotations", headers=staff["it"], json={"vendor_name": "Local Shop", "amount": "1000"})
    db.get(User, staff["ids"]["it"]).department = "Operations"
    db.commit()
    refused = client.post(f"/api/approvals/{draft['id']}/submit", headers=staff["it"])
    assert refused.status_code == 403 and "Admin or IT Admin" in refused.json()["detail"]
    assert _status(client, staff, draft["id"]) == "DRAFT"


def test_other_kinds_of_request_keep_their_own_creation_rule(client: TestClient, staff):
    other = {"request_type": "OTHER", "title": "Something", "details": "A reason"}
    assert client.post("/api/approvals", headers=staff["ops"], json=other).status_code == 201  # Approvals write, as before


# ------------------------------------------------------------------ 2. placing the order and completing


@pytest.mark.parametrize("who", NOT_IT_ADMIN)
def test_nobody_outside_admin_or_it_admin_can_complete_a_procurement_request(client: TestClient, staff, who: str):
    req = _ordered(client, staff)
    refused = client.post(f"/api/approvals/{req['id']}/complete", headers=staff[who], json={"comment": "Done"})
    assert refused.status_code == 403, refused.text
    assert _status(client, staff, req["id"]) == "APPROVED"


@pytest.mark.parametrize("who", ["it", "it2", "admin"])
def test_an_admin_or_it_admin_user_completes_once_the_order_is_placed(client: TestClient, staff, who: str):
    req = _ordered(client, staff)
    done = client.post(f"/api/approvals/{req['id']}/complete", headers=staff[who], json={"comment": "Laptops received"})
    assert done.status_code == 200, done.text
    assert done.json()["status"] == "COMPLETED" and done.json()["completed_at"]


def test_an_unauthenticated_call_cannot_complete(client: TestClient, staff):
    req = _ordered(client, staff)
    assert client.post(f"/api/approvals/{req['id']}/complete", json={}).status_code == 401
    assert _status(client, staff, req["id"]) == "APPROVED"


def test_completion_keeps_its_existing_checks_for_it_admin(client: TestClient, staff):
    pending = _sent(client, staff)
    early = client.post(f"/api/approvals/{pending['id']}/complete", headers=staff["it"], json={})
    assert early.status_code == 400 and "approved" in early.json()["detail"]
    # Not placed yet: approved, but the order comes first.
    assert _decide(client, staff, "ops", pending["id"]).status_code == 200
    assert _decide(client, staff, "acc", pending["id"]).status_code == 200
    no_order = client.post(f"/api/approvals/{pending['id']}/complete", headers=staff["it"], json={})
    assert no_order.status_code == 400 and "order" in no_order.json()["detail"]
    # The permission is checked first: another department gets 403 whatever the state of the request.
    assert client.post(f"/api/approvals/{pending['id']}/complete", headers=staff["ops"], json={}).status_code == 403


def test_the_page_is_told_who_may_complete(client: TestClient, staff):
    req = _approved(client, staff)

    def can_complete(who):
        return client.get(f"/api/approvals/{req['id']}", headers=staff[who]).json()["can_complete"]

    assert can_complete("it") is False  # approved, but the order is not placed yet
    client.post(f"/api/approvals/{req['id']}/order", headers=staff["it"], json={"order_reference": "PO-7"})
    assert [can_complete(w) for w in ("it", "it2", "admin")] == [True, True, True]
    assert [can_complete(w) for w in ("ops", "acc")] == [False, False]
    client.post(f"/api/approvals/{req['id']}/complete", headers=staff["it"], json={})
    assert can_complete("it") is False  # already completed


@pytest.mark.parametrize("who", ["ops", "acc", "ops_other", "hr", NO_DEPARTMENT])
def test_only_admin_or_it_admin_places_the_order_whatever_the_state_of_the_request(client: TestClient, staff, who: str):
    pending = _sent(client, staff)
    assert client.post(f"/api/approvals/{pending['id']}/order", headers=staff[who], json={"order_reference": "PO-1"}).status_code == 403
    assert _decide(client, staff, "ops", pending["id"]).status_code == 200
    assert _decide(client, staff, "acc", pending["id"]).status_code == 200
    assert client.post(f"/api/approvals/{pending['id']}/order", headers=staff[who], json={"order_reference": "PO-1"}).status_code == 403
    assert client.post(f"/api/approvals/{pending['id']}/order", json={"order_reference": "PO-1"}).status_code == 401


# ------------------------------------------------------------------ 3. who can see a Procurement request


def test_a_sent_procurement_request_is_visible_to_the_chain_and_the_it_team_only(client: TestClient, staff):
    req = _sent(client, staff)
    path = f"/api/approvals/{req['id']}"
    for who in CAN_SEE:
        assert client.get(path, headers=staff[who]).status_code == 200, who
        assert client.get(path + "/events", headers=staff[who]).status_code == 200, who
        assert req["id"] in [r["id"] for r in client.get("/api/approvals", headers=staff[who]).json()], who
    for who in CANNOT_SEE:
        assert client.get(path, headers=staff[who]).status_code == 403, who
        assert client.get(path + "/events", headers=staff[who]).status_code == 403, who
        assert req["id"] not in [r["id"] for r in client.get("/api/approvals", headers=staff[who]).json()], who


def test_the_list_never_shows_what_the_detail_page_would_refuse(client: TestClient, staff):
    ids = [_sent(client, staff)["id"], _draft(client, staff)["id"]]
    for who in [*CAN_SEE, *CANNOT_SEE]:
        listed = {r["id"] for r in client.get("/api/approvals", headers=staff[who]).json()}
        for rid in ids:
            opens = client.get(f"/api/approvals/{rid}", headers=staff[who]).status_code == 200
            assert (rid in listed) == opens, (who, rid)


def test_supporting_documents_are_as_private_as_the_request(client: TestClient, staff):
    req = _sent(client, staff, with_document=True)
    doc = req_doc = client.get(f"/api/approvals/{req['id']}", headers=staff["it"]).json()["documents"][0]["id"]
    for who in CAN_SEE:
        assert client.get(f"/api/approvals/{req['id']}/documents/{doc}", headers=staff[who]).status_code == 200, who
        assert client.get(f"/api/files/{req_doc}", headers=staff[who]).status_code == 200, who
    for who in CANNOT_SEE:
        assert client.get(f"/api/approvals/{req['id']}/documents/{doc}", headers=staff[who]).status_code == 403, who
        assert client.get(f"/api/files/{req_doc}", headers=staff[who]).status_code == 403, who  # the other route to the same file
        assert client.get(f"/api/files/{req_doc}/verify", headers=staff[who]).status_code == 403, who


def test_a_draft_is_private_to_the_requester_and_the_it_team(client: TestClient, staff):
    draft = _draft(client, staff)
    for who in ("it", "it2", "admin"):
        assert client.get(f"/api/approvals/{draft['id']}", headers=staff[who]).status_code == 200, who
    for who in ("ops", "acc", *CANNOT_SEE):  # the chain is attached when the request is sent
        assert client.get(f"/api/approvals/{draft['id']}", headers=staff[who]).status_code == 403, who


def test_hr_sees_and_acts_only_where_the_chain_names_it(client: TestClient, staff):
    before = _sent(client, staff)  # sent under the chain without HR
    for who in ("hr", "hr_other"):
        assert client.get(f"/api/approvals/{before['id']}", headers=staff[who]).status_code == 403

    _chain(client, staff, ("Operations approval", ["ops"]), ("HR approval", ["hr"]), ("Accounts approval", ["acc"]))
    req = _sent(client, staff)
    path = f"/api/approvals/{req['id']}"
    assert client.get(path, headers=staff["hr"]).status_code == 200
    assert client.get(path, headers=staff["hr_other"]).status_code == 403  # same department, not named
    assert client.get(f"/api/approvals/{before['id']}", headers=staff["hr"]).status_code == 403  # the older request keeps its own chain

    assert _decide(client, staff, "hr", req["id"]).status_code == 403  # Operations is the active stage
    assert _decide(client, staff, "acc", req["id"]).status_code == 403
    assert _decide(client, staff, "ops", req["id"]).status_code == 200
    assert _decide(client, staff, "acc", req["id"]).status_code == 403  # the HR stage is active now
    assert _decide(client, staff, "hr_other", req["id"]).status_code == 403
    assert _decide(client, staff, "ops", req["id"]).status_code == 409  # Operations already decided
    assert _decide(client, staff, "hr", req["id"]).status_code == 200
    assert _decide(client, staff, "acc", req["id"]).status_code == 200
    assert _status(client, staff, req["id"]) == "APPROVED"


def test_the_chain_a_request_was_sent_with_decides_who_sees_it(client: TestClient, staff):
    old = _sent(client, staff)
    _chain(client, staff, ("Operations approval", ["ops_other"]), ("Accounts approval", ["acc_other"]))
    for who in ("ops", "acc"):  # still named on the request that was sent to them
        assert client.get(f"/api/approvals/{old['id']}", headers=staff[who]).status_code == 200
    for who in ("ops_other", "acc_other"):
        assert client.get(f"/api/approvals/{old['id']}", headers=staff[who]).status_code == 403
    new = _sent(client, staff)
    assert client.get(f"/api/approvals/{new['id']}", headers=staff["ops_other"]).status_code == 200
    assert client.get(f"/api/approvals/{new['id']}", headers=staff["ops"]).status_code == 403


def test_other_kinds_of_request_keep_their_current_visibility(client: TestClient, staff):
    made = client.post("/api/approvals", headers=staff["ops"], json={"request_type": "OTHER", "title": "Something", "details": "A reason"})
    assert made.status_code == 201
    assert client.get(f"/api/approvals/{made.json()['id']}", headers=staff["acc_other"]).status_code == 200  # anyone who reads Approvals


# ------------------------------------------------------------------ 4. seeing is not deciding


@pytest.mark.parametrize("action", ["approve", "reject", "send-back"])
def test_seeing_a_request_does_not_grant_the_right_to_decide_it(client: TestClient, staff, action: str):
    _chain(client, staff, ("Operations approval", ["ops", "hr"]), ("Accounts approval", ["acc"]))
    req = _sent(client, staff)
    for who in ("acc", "it", "it2", "admin"):  # can see it, but the stage is not theirs (or it is their own request)
        assert _decide(client, staff, who, req["id"], action).status_code == 403, who
    for who in ("ops_other", "acc_other", "hr_other", NO_DEPARTMENT):  # cannot even see it
        assert _decide(client, staff, who, req["id"], action).status_code == 403, who
    assert client.post(f"/api/approvals/{req['id']}/{action}", json={"comment": "x"}).status_code == 401
    assert _status(client, staff, req["id"]) == "PENDING"


def test_the_first_valid_response_at_the_active_stage_wins(client: TestClient, staff):
    _chain(client, staff, ("Operations approval", ["ops", "hr"]), ("Accounts approval", ["acc"]))
    req = _sent(client, staff)
    assert _decide(client, staff, "ops", req["id"]).status_code == 200
    for action in ("approve", "reject", "send-back"):  # HR was entitled to act too, but arrived second
        late = _decide(client, staff, "hr", req["id"], action)
        assert late.status_code == 409 and "already approved by OPS" in late.json()["detail"]
    assert _decide(client, staff, "ops", req["id"]).status_code == 409  # Operations is finished: only Accounts can act now
    assert _decide(client, staff, "acc", req["id"]).status_code == 200
    assert _status(client, staff, req["id"]) == "APPROVED"


def test_the_requester_cannot_approve_unless_an_admin_allowed_self_approval(client: TestClient, staff):
    req = _sent(client, staff)
    assert _decide(client, staff, "it", req["id"]).status_code == 403  # not on the chain
    _chain(client, staff, ("Operations approval", ["it", "ops"]), ("Accounts approval", ["acc"]))
    own = _sent(client, staff)
    assert _decide(client, staff, "it", own["id"]).status_code == 403  # on the chain, own request, setting off
    assert client.put("/api/settings/approvals", headers=staff["admin"], json={"allow_self_approval": True}).status_code == 200
    assert _decide(client, staff, "it", own["id"]).status_code == 200  # only by the Admin's explicit choice


def test_seeing_a_request_does_not_let_anyone_change_it(client: TestClient, staff):
    req = _sent(client, staff)
    rid = req["id"]
    for who in ("ops", "acc", "it2"):  # all can open it; none raised it
        assert client.put(f"/api/approvals/{rid}", headers=staff[who], json={"quantity": 99}).status_code == 403, who
        assert client.post(f"/api/approvals/{rid}/submit", headers=staff[who]).status_code == 403, who
        assert client.post(f"/api/approvals/{rid}/quotations", headers=staff[who], json={"vendor_name": "X", "amount": "1"}).status_code == 403, who
        assert client.post(f"/api/approvals/{rid}/cancel", headers=staff[who], json={"comment": "No"}).status_code == 403, who
        assert client.post(f"/api/approvals/{rid}/resend", headers=staff[who]).status_code == 403, who
        assert client.post(f"/api/approvals/{rid}/reassign", headers=staff[who], json={"user_id": staff["ids"]["ops_other"]}).status_code == 403, who
        assert client.post(f"/api/approvals/{rid}/documents", headers=staff[who], files={"file": ("x.pdf", io.BytesIO(b"%PDF-1.4"), "application/pdf")}).status_code == 403, who
    for who in ("ops", "acc"):
        assert client.post(f"/api/approvals/{rid}/complete", headers=staff[who], json={}).status_code == 403, who
        assert client.post(f"/api/approvals/{rid}/order", headers=staff[who], json={"order_reference": "PO-1"}).status_code == 403, who
    seen = client.get(f"/api/approvals/{rid}", headers=staff["it"]).json()
    assert seen["status"] == "PENDING" and seen["quantity"] == 3 and len(seen["quotations"]) == 1


# ------------------------------------------------------------------ 5. notices still work


def test_the_approval_notices_still_reach_the_chain_and_the_it_team(client: TestClient, staff, db: Session):
    req = _sent(client, staff)
    first = db.query(EmailOutbox).filter(EmailOutbox.related_type == "approval", EmailOutbox.subject.like("%Approval needed%")).one()
    assert first.to_addrs == "ops@test.com" and req["reference_no"] in first.subject
    assert _decide(client, staff, "ops", req["id"]).status_code == 200
    second = db.query(EmailOutbox).filter(EmailOutbox.related_type == "approval", EmailOutbox.subject.like("%Approval needed%")).order_by(EmailOutbox.id).all()
    assert [row.to_addrs for row in second] == ["ops@test.com", "acc@test.com"]
    assert _decide(client, staff, "acc", req["id"]).status_code == 200
    final = db.query(EmailOutbox).filter(EmailOutbox.subject.like("%Your request was approved%")).one()
    assert set(final.to_addrs.split(", ")) == {"it@test.com", "it2@test.com"}
