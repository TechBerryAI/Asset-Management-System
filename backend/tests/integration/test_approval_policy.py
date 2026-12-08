"""Company approval policy: one chain for every purchase, named approvers and backups who can all
decide from the start (the first to decide locks the step), working-day deadlines that skip company
working-day deadlines, a notice to the requester when a step is late, resend, admin reassign, and IT-only ordering."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.approval import ApprovalStep
from app.models.audit_log import AuditLog
from app.models.email import EmailOutbox
from app.services import approvals, notifications
from tests.fixtures.users import _login_headers

pytestmark = pytest.mark.quotation_flow
PASSWORD = "Reader2026Pass!"
PEOPLE = {
    "it": ("IT Person", "IT Admin"),
    "it2": ("Second IT", "IT Admin"),
    "rahul": ("Rahul Roshan", "Operations"),
    "nikhil": ("Nikhil Raut", "Operations"),
    "chetan": ("Chetan Gore", "HR"),  # HR, but named as the second Operations backup
    "manohar": ("Manohar Naik", "Accounts"),
    "vrinda": ("Vrinda Sawant", "Accounts"),
    "janavi": ("Janavi Utekar", "HR"),  # HR backup only, never a purchase approver
}


@pytest.fixture(autouse=True)
def quiet_mail(monkeypatch):
    monkeypatch.setattr(notifications, "send_message", lambda config, **kw: None)


@pytest.fixture
def team(client: TestClient, auth_headers: dict, db: Session) -> dict:
    out: dict = {"admin": {"headers": auth_headers}}
    for key, (name, dept) in PEOPLE.items():
        made = client.post(
            "/api/users",
            headers=auth_headers,
            json={"email": f"{key}@test.com", "full_name": name, "password": PASSWORD, "department": dept},
        )
        assert made.status_code == 201, made.text
        out[key] = {"id": made.json()["id"], "headers": _login_headers(client, f"{key}@test.com", PASSWORD), "name": name}
    return out


@pytest.fixture
def chain(client: TestClient, team: dict) -> dict:
    """The company chain: Operations (Rahul, Nikhil, Chetan) then Accounts (Manohar, Vrinda). All are equal."""

    def step(label, names):
        return {"label": label, "approver_user_ids": [team[n]["id"] for n in names], "time_limit_days": 2}

    steps = [step("Operations approval", ["rahul", "nikhil", "chetan"]), step("Accounts approval", ["manohar", "vrinda"])]
    rules = [{"request_type": kind, "name": kind.title(), "steps": steps} for kind in ("PROCUREMENT", "DISPOSAL")]
    made = client.put("/api/approvals/rules", headers=team["admin"]["headers"], json=rules)
    assert made.status_code == 200, made.text
    return team


def purchase(client, team, amount="50000.00", submit=True) -> dict:
    made = client.post(
        "/api/approvals",
        headers=team["it"]["headers"],
        json={"request_type": "PROCUREMENT", "title": "Laptops for joiners", "details": "Two engineers join next month", "item_description": "Dell Latitude", "quantity": 2},
    )
    assert made.status_code == 201, made.text
    req = made.json()
    quoted = client.post(f"/api/approvals/{req['id']}/quotations", headers=team["it"]["headers"], json={"vendor_name": "Local Shop", "amount": amount})
    assert quoted.status_code == 201, quoted.text
    if not submit:
        return quoted.json()
    sent = client.post(f"/api/approvals/{req['id']}/submit", headers=team["it"]["headers"])
    assert sent.status_code == 200, sent.text
    return sent.json()


def decide(client, team, who, request_id, action="approve", comment=None):
    return client.post(f"/api/approvals/{request_id}/{action}", headers=team[who]["headers"], json={"comment": comment})


def test_every_purchase_has_the_same_chain_whatever_the_amount(client, chain):
    chains = []
    for amount in ("500.00", "49999.00", "4500000.00"):
        req = purchase(client, chain, amount)
        chains.append([s["label"] for s in req["steps"]])
    assert chains == [["Operations approval", "Accounts approval"]] * 3


def test_a_backup_can_approve_from_the_start_and_is_recorded(client, chain):
    req = purchase(client, chain)
    first = decide(client, chain, "nikhil", req["id"])
    assert first.status_code == 200, first.text
    step = first.json()["steps"][0]
    assert (step["status"], step["acted_by_name"]) == ("APPROVED", "Nikhil Raut")
    assert first.json()["current_step_label"] == "Accounts approval"


def test_the_second_person_is_told_who_already_decided_and_nothing_breaks(client, chain, db: Session):
    req = purchase(client, chain)
    assert decide(client, chain, "nikhil", req["id"]).status_code == 200
    late = decide(client, chain, "rahul", req["id"])
    assert late.status_code == 409 and "already approved by Nikhil Raut" in late.json()["detail"]
    also = decide(client, chain, "chetan", req["id"], "reject", "no")
    assert also.status_code == 409
    view = client.get(f"/api/approvals/{req['id']}", headers=chain["admin"]["headers"]).json()
    assert [s["status"] for s in view["steps"]] == ["APPROVED", "PENDING"] and view["status"] == "PENDING"
    assert db.query(ApprovalStep).filter(ApprovalStep.request_id == req["id"], ApprovalStep.status == "APPROVED").count() == 1


def test_two_approvers_acting_at_the_same_moment_only_one_wins(client, chain, db: Session):
    req = purchase(client, chain)
    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(lambda who: decide(client, chain, who, req["id"]), ["rahul", "nikhil", "chetan"]))
    codes = sorted(r.status_code for r in results)
    assert codes == [200, 409, 409], [r.text for r in results]
    view = client.get(f"/api/approvals/{req['id']}", headers=chain["admin"]["headers"]).json()
    assert [s["status"] for s in view["steps"]] == ["APPROVED", "PENDING"]
    approvals_logged = db.query(AuditLog).filter(AuditLog.action == "APPROVAL_STEP_APPROVED", AuditLog.reference_no == req["reference_no"]).count()
    assert approvals_logged == 1


def test_chetan_is_an_operations_backup_while_staying_in_hr_and_janavi_is_not_an_approver(client, chain):
    req = purchase(client, chain)
    seen = client.get(f"/api/approvals/{req['id']}", headers=chain["chetan"]["headers"]).json()
    assert seen["can_act"] is True
    assert decide(client, chain, "janavi", req["id"]).status_code == 403
    assert decide(client, chain, "vrinda", req["id"]).status_code == 403  # Accounts backup does not decide Operations
    ok = decide(client, chain, "chetan", req["id"])
    assert ok.status_code == 200 and ok.json()["steps"][0]["acted_by_name"] == "Chetan Gore"
    users = {u["full_name"]: u for u in client.get("/api/users", headers=chain["admin"]["headers"]).json()}
    assert users["Chetan Gore"]["department"] == "HR"


def test_accounts_second_and_accounts_backup(client, chain):
    req = purchase(client, chain)
    assert decide(client, chain, "vrinda", req["id"]).status_code == 403  # not their step yet
    assert decide(client, chain, "rahul", req["id"]).status_code == 200
    done = decide(client, chain, "vrinda", req["id"])
    assert done.status_code == 200 and done.json()["status"] == "APPROVED"
    assert done.json()["steps"][1]["acted_by_name"] == "Vrinda Sawant"


def test_deadlines_count_monday_to_friday_only():
    wed = datetime(2026, 12, 2, 10, 0, tzinfo=approvals.IST)
    assert approvals.add_working_days(wed, 2).astimezone(approvals.IST).date() == date(2026, 12, 4)
    fri = datetime(2026, 12, 4, 10, 0, tzinfo=approvals.IST)
    assert approvals.add_working_days(fri, 2).astimezone(approvals.IST).date() == date(2026, 12, 8)  # Monday and Tuesday
    sat = datetime(2026, 12, 5, 10, 0, tzinfo=approvals.IST)
    assert approvals.add_working_days(sat, 0).astimezone(approvals.IST).date() == date(2026, 12, 7)  # next working day


def test_there_is_no_holiday_calendar_any_more(client, chain):
    for method, path in (("get", "/api/settings/holidays"), ("post", "/api/settings/holidays"), ("put", "/api/settings/holidays/1"), ("delete", "/api/settings/holidays/1")):
        response = getattr(client, method)(path, headers=chain["admin"]["headers"], **({"json": {}} if method in ("post", "put") else {}))
        assert response.status_code in (404, 405), (method, path, response.status_code)


def test_a_late_step_tells_the_requester_who_can_then_resend(client, chain, db: Session):
    req = purchase(client, chain)
    it = chain["it"]["headers"]
    assert client.post(f"/api/approvals/{req['id']}/resend", headers=it).status_code == 400  # not late yet
    assert client.get(f"/api/approvals/{req['id']}", headers=it).json()["can_resend"] is False

    step = db.query(ApprovalStep).filter(ApprovalStep.request_id == req["id"], ApprovalStep.step_no == 1).one()
    step.due_at = approvals.now_utc() - timedelta(hours=2)
    db.commit()
    assert approvals.process_due_steps(db) == 1
    told = db.query(EmailOutbox).filter(EmailOutbox.subject.like("%Still waiting for approval%")).one()
    assert told.to_addrs == "it@test.com"
    assert db.query(EmailOutbox).filter(EmailOutbox.subject.like("%Escalated%")).count() == 0

    assert client.get(f"/api/approvals/{req['id']}", headers=it).json()["can_resend"] is True
    assert client.post(f"/api/approvals/{req['id']}/resend", headers=chain["rahul"]["headers"]).status_code == 403
    before = db.query(EmailOutbox).filter(EmailOutbox.subject.like("%Approval needed%")).count()
    again = client.post(f"/api/approvals/{req['id']}/resend", headers=it)
    assert again.status_code == 200, again.text
    assert again.json()["can_resend"] is False and datetime.fromisoformat(again.json()["steps"][0]["due_at"]) > approvals.now_utc()
    assert db.query(EmailOutbox).filter(EmailOutbox.subject.like("%Approval needed%")).count() == before + 1
    db.expire_all()
    assert db.get(ApprovalStep, step.id).reminded_at is None
    assert db.query(AuditLog).filter(AuditLog.action == "APPROVAL_RESENT").count() == 1
    # The same request goes on: it can still be approved.
    assert decide(client, chain, "rahul", req["id"]).status_code == 200


def test_an_admin_can_bring_someone_in_earlier_and_it_is_audited(client, chain, db: Session):
    req = purchase(client, chain)
    admin = chain["admin"]["headers"]
    assert client.post(f"/api/approvals/{req['id']}/reassign", headers=chain["it"]["headers"], json={"user_id": chain["janavi"]["id"]}).status_code == 403
    assert client.post(f"/api/approvals/{req['id']}/reassign", headers=admin, json={"user_id": chain["nikhil"]["id"]}).status_code == 400  # already can
    moved = client.post(f"/api/approvals/{req['id']}/reassign", headers=admin, json={"user_id": chain["janavi"]["id"], "comment": "Rahul is travelling"})
    assert moved.status_code == 200, moved.text
    assert "Janavi Utekar" in moved.json()["steps"][0]["approver_names"]
    assert db.query(EmailOutbox).filter(EmailOutbox.subject.like("%Assigned to you%"), EmailOutbox.to_addrs == "janavi@test.com").count() == 1
    row = db.query(AuditLog).filter(AuditLog.action == "APPROVAL_REASSIGNED").one()
    assert row.reason == "Rahul is travelling" and "Janavi Utekar" in row.summary
    assert decide(client, chain, "janavi", req["id"]).status_code == 200


def test_the_scheduled_job_delivers_approval_notices_and_the_late_notice(client, chain, db: Session, monkeypatch):
    """The background job (run_once) sends the queued notices; nothing is sent at submit time."""
    from sqlalchemy.orm import sessionmaker

    from app.services import email_jobs

    sent: list[dict] = []
    monkeypatch.setattr(notifications, "send_message", lambda config, **kw: sent.append(kw))
    monkeypatch.setattr(notifications, "smtp_config", lambda d: notifications.SmtpConfig(host="smtp.test", port=587, use_tls=True, username="u", password="p", from_address="from@test.com"))
    factory = sessionmaker(bind=db.get_bind())

    req = purchase(client, chain)
    assert sent == []  # internal notices wait for the job
    queued = db.query(EmailOutbox).filter(EmailOutbox.subject.like("%Approval needed%")).all()
    assert queued and all(row.status == "QUEUED" for row in queued)

    email_jobs.run_once(factory, reminders=True)
    db.expire_all()
    recipients = {a for kw in sent for a in kw["to"]}
    assert {"rahul@test.com", "nikhil@test.com", "chetan@test.com"} <= recipients  # everyone on the Operations step
    assert "manohar@test.com" not in recipients  # Accounts is told only when it is their turn
    assert all(row.status == "SENT" for row in db.query(EmailOutbox).filter(EmailOutbox.subject.like("%Approval needed%")))

    sent.clear()
    step = db.query(ApprovalStep).filter(ApprovalStep.request_id == req["id"], ApprovalStep.step_no == 1).one()
    step.due_at = approvals.now_utc() - timedelta(hours=3)
    db.commit()
    email_jobs.run_once(factory, reminders=True)
    late = [kw for kw in sent if "Still waiting for approval" in kw["subject"]]
    assert [kw["to"] for kw in late] == [["it@test.com"]]
    sent.clear()
    email_jobs.run_once(factory, reminders=True)
    assert not [kw for kw in sent if "Still waiting for approval" in kw["subject"]]  # told once only


# ---------------------------------------------------------------- final policy: more checks


def test_nothing_falls_back_to_a_department_or_an_admin_when_the_chain_is_missing(client, team):
    """No saved chain means a clear configuration error, never an unintended chain."""
    made = client.post(
        "/api/approvals",
        headers=team["it"]["headers"],
        json={"request_type": "PROCUREMENT", "title": "Laptops", "details": "Joiners", "item_description": "Dell", "quantity": 1},
    ).json()
    client.post(f"/api/approvals/{made['id']}/quotations", headers=team["it"]["headers"], json={"vendor_name": "Local Shop", "amount": "10.00"})
    refused = client.post(f"/api/approvals/{made['id']}/submit", headers=team["it"]["headers"])
    assert refused.status_code == 409
    assert "No approval chain is set up" in refused.json()["detail"] and "Settings > Approval rules" in refused.json()["detail"]
    assert client.get(f"/api/approvals/{made['id']}", headers=team["admin"]["headers"]).json()["status"] == "DRAFT"


def test_a_chain_whose_approver_lost_access_cannot_be_used(client, chain, db: Session):
    from app.models.user import User

    for who in ("rahul", "nikhil", "chetan"):
        db.query(User).filter(User.id == chain[who]["id"]).update({"is_active": False})
    db.commit()
    made = client.post(
        "/api/approvals",
        headers=chain["it"]["headers"],
        json={"request_type": "PROCUREMENT", "title": "Laptops", "details": "Joiners", "item_description": "Dell", "quantity": 1},
    ).json()
    client.post(f"/api/approvals/{made['id']}/quotations", headers=chain["it"]["headers"], json={"vendor_name": "Local Shop", "amount": "10.00"})
    refused = client.post(f"/api/approvals/{made['id']}/submit", headers=chain["it"]["headers"])
    assert refused.status_code == 409 and "Operations approval has no active approver" in refused.json()["detail"]


def test_everyone_on_each_stage_sees_it_and_can_act_the_moment_it_opens(client, chain):
    req = purchase(client, chain)
    for who in ("rahul", "nikhil", "chetan"):
        assert [r["id"] for r in client.get("/api/approvals/waiting", headers=chain[who]["headers"]).json()] == [req["id"]]
        assert client.get(f"/api/approvals/{req['id']}", headers=chain[who]["headers"]).json()["can_act"] is True
    for who in ("manohar", "vrinda", "janavi"):
        assert client.get("/api/approvals/waiting", headers=chain[who]["headers"]).json() == []
    assert decide(client, chain, "rahul", req["id"]).status_code == 200
    # Operations is closed for everybody else; Accounts is open for both of its approvers.
    for who in ("nikhil", "chetan"):
        assert client.get("/api/approvals/waiting", headers=chain[who]["headers"]).json() == []
        assert client.get(f"/api/approvals/{req['id']}", headers=chain[who]["headers"]).json()["can_act"] is False
        late = decide(client, chain, who, req["id"])
        assert late.status_code == 409 and "already approved by Rahul Roshan" in late.json()["detail"]
    for who in ("manohar", "vrinda"):
        assert [r["id"] for r in client.get("/api/approvals/waiting", headers=chain[who]["headers"]).json()] == [req["id"]]
    done = decide(client, chain, "vrinda", req["id"])
    assert done.status_code == 200 and done.json()["status"] == "APPROVED"
    assert [s["acted_by_name"] for s in done.json()["steps"]] == ["Rahul Roshan", "Vrinda Sawant"]
    gone = decide(client, chain, "manohar", req["id"])
    assert gone.status_code == 409 and "already approved by Vrinda Sawant" in gone.json()["detail"]


def test_a_rejection_by_the_first_responder_closes_the_stage_for_the_others(client, chain):
    req = purchase(client, chain)
    assert decide(client, chain, "chetan", req["id"], "reject").status_code == 400  # a reason is required
    rejected = decide(client, chain, "chetan", req["id"], "reject", "Over budget this quarter")
    assert rejected.status_code == 200 and rejected.json()["status"] == "REJECTED"
    assert rejected.json()["steps"][0]["acted_by_name"] == "Chetan Gore"
    other = decide(client, chain, "rahul", req["id"])
    assert other.status_code == 409 and "already rejected by Chetan Gore" in other.json()["detail"]
    assert decide(client, chain, "manohar", req["id"]).status_code == 400  # Accounts never gets it


def test_send_back_needs_correction_instructions_and_the_requester_can_resubmit(client, chain):
    req = purchase(client, chain)
    empty = decide(client, chain, "nikhil", req["id"], "send-back")
    assert empty.status_code == 400 and "correction instructions" in empty.json()["detail"]
    back = decide(client, chain, "nikhil", req["id"], "send-back", "Add the model number and a second quotation")
    assert back.status_code == 200 and back.json()["status"] == "SENT_BACK"
    assert decide(client, chain, "rahul", req["id"]).status_code == 409
    mine = client.get(f"/api/approvals/{req['id']}", headers=chain["it"]["headers"]).json()
    assert mine["can_edit"] is True and mine["steps"][0]["comment"] == "Add the model number and a second quotation"
    again = client.post(f"/api/approvals/{req['id']}/submit", headers=chain["it"]["headers"])
    assert again.status_code == 200 and again.json()["status"] == "PENDING"
    # A fresh round: everyone on Operations is open again.
    assert client.get(f"/api/approvals/{req['id']}", headers=chain["chetan"]["headers"]).json()["can_act"] is True


def test_concurrent_decisions_on_both_stages_and_mixed_actions_produce_one_outcome(client, chain, db: Session):
    # Stage 1: approve, reject and send back arrive together. Exactly one wins.
    req = purchase(client, chain)
    jobs = [("rahul", "approve", None), ("nikhil", "reject", "No"), ("chetan", "send-back", "Fix it"), ("rahul", "approve", None)]
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda j: decide(client, chain, j[0], req["id"], j[1], j[2]), jobs))
    assert sorted(r.status_code for r in results) == [200, 409, 409, 409], [r.text for r in results]
    db.expire_all()
    first = db.query(ApprovalStep).filter(ApprovalStep.request_id == req["id"], ApprovalStep.step_no == 1).one()
    assert first.status in ("APPROVED", "REJECTED", "SENT_BACK") and first.acted_by_name
    decided = db.query(AuditLog).filter(AuditLog.reference_no == req["reference_no"], AuditLog.action.in_(("APPROVAL_STEP_APPROVED", "APPROVAL_REJECTED", "APPROVAL_SENT_BACK"))).count()
    assert decided == 1

    # Stage 2 of a request that was approved: two Accounts approvers at once.
    ok = purchase(client, chain)
    assert decide(client, chain, "nikhil", ok["id"]).status_code == 200
    with ThreadPoolExecutor(max_workers=2) as pool:
        both = list(pool.map(lambda who: decide(client, chain, who, ok["id"]), ["manohar", "vrinda"]))
    assert sorted(r.status_code for r in both) == [200, 409]
    final = client.get(f"/api/approvals/{ok['id']}", headers=chain["admin"]["headers"]).json()
    assert final["status"] == "APPROVED"
    approvals_logged = db.query(AuditLog).filter(AuditLog.reference_no == ok["reference_no"], AuditLog.action == "APPROVAL_APPROVED").count()
    assert approvals_logged == 1


def test_who_can_place_an_order_is_decided_by_the_it_admin_department_alone(client, chain, db: Session):
    """The Admin role is not enough, and neither are the approvers."""
    req = purchase(client, chain)
    assert decide(client, chain, "rahul", req["id"]).status_code == 200
    assert decide(client, chain, "manohar", req["id"]).status_code == 200
    order = f"/api/approvals/{req['id']}/order"
    body = {"order_reference": "PO-9"}
    for who in ("rahul", "nikhil", "chetan", "manohar", "vrinda"):
        assert client.post(order, headers=chain[who]["headers"], json=body).status_code == 403, who
        assert client.get(f"/api/approvals/{req['id']}", headers=chain[who]["headers"]).json()["can_order"] is False
    # Janavi (HR, on no stage) cannot place orders either, and cannot even open the request.
    assert client.post(order, headers=chain["janavi"]["headers"], json=body).status_code == 403
    assert client.get(f"/api/approvals/{req['id']}", headers=chain["janavi"]["headers"]).status_code == 403
    # An ordinary Admin (role Admin, no department) cannot place orders, and is not shown the control.
    refused = client.post(order, headers=chain["admin"]["headers"], json=body)
    assert refused.status_code == 403 and "IT Admin" in refused.json()["detail"]
    assert client.get(f"/api/approvals/{req['id']}", headers=chain["admin"]["headers"]).json()["can_order"] is False
    # IT Admin department users can, whoever raised the request.
    assert client.get(f"/api/approvals/{req['id']}", headers=chain["it2"]["headers"]).json()["can_order"] is True
    assert client.post(order, headers=chain["it2"]["headers"], json=body).status_code == 200


def test_an_admin_who_is_also_in_the_it_admin_department_can_place_orders(client, chain, db: Session):
    from app.models.user import User

    admin_user = db.query(User).filter(User.role == "Admin").first()
    admin_user.department = "IT Admin"
    db.commit()
    req = purchase(client, chain)
    assert decide(client, chain, "rahul", req["id"]).status_code == 200
    assert decide(client, chain, "manohar", req["id"]).status_code == 200
    assert client.post(f"/api/approvals/{req['id']}/order", headers=chain["admin"]["headers"], json={"order_reference": "PO-10"}).status_code == 200


def test_approval_notices_name_the_stage_carry_a_link_and_say_the_first_to_act_decides(client, chain, db: Session, monkeypatch):
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "app_base_url", "https://assets.example.test/")
    req = purchase(client, chain)
    rows = db.query(EmailOutbox).filter(EmailOutbox.subject.like("%Approval needed%")).all()
    assert len(rows) == 1
    notice = rows[0]
    assert sorted(notice.to_addrs.split(", ")) == ["chetan@test.com", "nikhil@test.com", "rahul@test.com"]
    assert f"https://assets.example.test/approvals/{req['id']}" in notice.body
    assert "Operations approval" in notice.body and req["reference_no"] in notice.subject
    assert "first person to approve, reject or send it back decides the stage" in notice.body
    assert "wait" not in notice.body.lower()
    assert "Recommended quotation: Local Shop, INR 50,000.00" in notice.body
    assert "Asset:" not in notice.body and "not given" not in notice.body  # only facts that exist

    # When Operations decides, every Accounts approver is told; the requester is not told yet.
    assert decide(client, chain, "nikhil", req["id"]).status_code == 200
    accounts = db.query(EmailOutbox).filter(EmailOutbox.subject.like("%Approval needed%")).order_by(EmailOutbox.id).all()
    assert len(accounts) == 2 and sorted(accounts[1].to_addrs.split(", ")) == ["manohar@test.com", "vrinda@test.com"]
    assert "Accounts approval" in accounts[1].body
    # When Accounts decides, the requester and the IT Admin team are told they can place the order.
    assert decide(client, chain, "vrinda", req["id"]).status_code == 200
    final = db.query(EmailOutbox).filter(EmailOutbox.subject.like("%Your request was approved%")).one()
    assert set(final.to_addrs.split(", ")) == {"it@test.com", "it2@test.com"}
    assert "place the order" in final.body and f"/approvals/{req['id']}" in final.body


def test_a_failed_send_is_retried_then_logged_and_never_duplicated(client, chain, db: Session, monkeypatch):
    from sqlalchemy.orm import sessionmaker

    from app.services import email_jobs
    from app.services.mail import MailError

    calls: list[list[str]] = []

    def failing(config, *, to, cc, subject, body, attachments=None, reply_to=None):
        calls.append(to)
        raise MailError("Sending failed: ConnectionRefusedError")

    monkeypatch.setattr(notifications, "send_message", failing)
    monkeypatch.setattr(notifications, "smtp_config", lambda d: notifications.SmtpConfig(host="smtp.test", port=587, use_tls=True, username="u", password="p", from_address="from@test.com"))
    factory = sessionmaker(bind=db.get_bind())
    purchase(client, chain)
    email_jobs.run_once(factory, reminders=False)
    db.expire_all()
    row = db.query(EmailOutbox).filter(EmailOutbox.subject.like("%Approval needed%")).one()
    assert (row.status, row.attempts) == ("QUEUED", 1) and "ConnectionRefusedError" in row.last_error
    assert db.query(AuditLog).filter(AuditLog.action == "EMAIL_RETRY_SCHEDULED").count() == 1
    email_jobs.run_once(factory, reminders=False)  # not due yet: the retry waits, nothing is sent twice
    assert len(calls) == 1
    row.next_attempt_at = approvals.now_utc() - timedelta(minutes=1)
    db.commit()
    for _ in range(3):
        email_jobs.run_once(factory, reminders=False)
        db.expire_all()
        row = db.query(EmailOutbox).filter(EmailOutbox.id == row.id).one()
        row.next_attempt_at = approvals.now_utc() - timedelta(minutes=1) if row.status == "QUEUED" else row.next_attempt_at
        db.commit()
    db.expire_all()
    row = db.query(EmailOutbox).filter(EmailOutbox.id == row.id).one()
    assert row.status == "FAILED" and row.attempts == 3
    assert db.query(AuditLog).filter(AuditLog.action == "EMAIL_FAILED").count() == 1


def test_repeated_job_runs_do_not_resend_an_approval_notice(client, chain, db: Session, monkeypatch):
    from sqlalchemy.orm import sessionmaker

    from app.services import email_jobs

    sent: list[list[str]] = []
    monkeypatch.setattr(notifications, "send_message", lambda config, **kw: sent.append(kw["to"]))
    monkeypatch.setattr(notifications, "smtp_config", lambda d: notifications.SmtpConfig(host="smtp.test", port=587, use_tls=True, username="u", password="p", from_address="from@test.com"))
    factory = sessionmaker(bind=db.get_bind())
    purchase(client, chain)
    for _ in range(4):
        email_jobs.run_once(factory, reminders=True)
    assert len(sent) == 1


def test_the_request_page_records_who_did_what_and_why(client, chain):
    req = purchase(client, chain)
    admin = chain["admin"]["headers"]
    assert client.post(f"/api/approvals/{req['id']}/reassign", headers=admin, json={"user_id": chain["janavi"]["id"], "comment": "Extra cover"}).status_code == 200
    assert decide(client, chain, "janavi", req["id"], "send-back", "Quote validity has expired").status_code == 200
    events = client.get(f"/api/approvals/{req['id']}/events", headers=chain["it"]["headers"])
    assert events.status_code == 200
    rows = [(e["action"], e["actor_name"], e["reason"]) for e in events.json()]
    assert ("APPROVAL_CREATED", "IT Person", None) in rows
    assert any(a == "APPROVAL_SUBMITTED" and n == "IT Person" for a, n, _ in rows)
    assert any(a == "APPROVAL_REASSIGNED" and r == "Extra cover" and n for a, n, r in rows)
    assert any(a == "APPROVAL_SENT_BACK" and n == "Janavi Utekar" and r == "Quote validity has expired" for a, n, r in rows)
    assert client.get(f"/api/approvals/{req['id']}/events", headers=chain["vrinda"]["headers"]).status_code == 200


def test_configuration_changes_are_listed_for_admins_only(client, chain):
    admin = chain["admin"]["headers"]
    history = client.get("/api/approvals/config-history", headers=admin)
    assert history.status_code == 200
    actions = [h["action"] for h in history.json()]
    assert actions == ["APPROVAL_RULES_CHANGED"]
    rules_row = next(h for h in history.json() if h["action"] == "APPROVAL_RULES_CHANGED")
    assert "Rahul Roshan" in rules_row["summary"] and "Vrinda Sawant" in rules_row["summary"]
    assert client.get("/api/approvals/config-history", headers=chain["it"]["headers"]).status_code == 403
    assert client.get("/api/approvals/config-history", headers=chain["rahul"]["headers"]).status_code == 403


def test_deadlines_use_the_company_time_zone_not_utc():
    # 19:00 UTC on Friday 4 Dec is 00:30 IST on Saturday 5 Dec: the clock that counts is IST.
    late_friday_utc = datetime(2026, 12, 4, 19, 0, tzinfo=timezone.utc)
    assert approvals.add_working_days(late_friday_utc, 1).astimezone(approvals.IST).date() == date(2026, 12, 7)
    # 18:00 UTC on Thursday 3 Dec is 23:30 IST the same Thursday: one working day later is Friday.
    thursday = datetime(2026, 12, 3, 18, 0, tzinfo=timezone.utc)
    assert approvals.add_working_days(thursday, 1).astimezone(approvals.IST).date() == date(2026, 12, 4)


def test_no_stale_sequential_or_amount_logic_remains():
    import inspect

    source = inspect.getsource(approvals)
    for stale in ("escalate_after_days", "escalated_at", "approver_department", "approver_designation", "DEFAULT_RULES", "_department_people"):
        assert stale not in source, stale


def test_lists_and_pages_show_the_recommended_quotation_amount(client, chain):
    req = purchase(client, chain, amount="64000.00")
    rows = client.get("/api/approvals/waiting", headers=chain["rahul"]["headers"]).json()
    assert [r["quoted_amount"] for r in rows] == ["64000.00"]
    assert client.get(f"/api/approvals/{req['id']}", headers=chain["it"]["headers"]).json()["quoted_amount"] == "64000.00"


