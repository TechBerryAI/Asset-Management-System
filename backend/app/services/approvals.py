"""Approval workflow (plan item 9): one state machine for procurement and disposal (and other requests).

Draft -> Pending step 1 ... n -> Approved -> Completed; also Sent back, Rejected, Cancelled.

- A requester never acts on their own request.
- Reject and Send back need a comment.
- An approved request is locked; a change needs a new request.
- Only the people an Admin names on a step can decide it, all of them from the start. The
  first to decide locks the step and is recorded; anyone else is told who already decided.
- The chain is the same whatever the amount. There is no department or Admin fallback: a
  request cannot be sent until an Admin has named approvers in Settings > Approval rules.
- A step not decided by its deadline (working days: Monday to Friday) tells the requester, who can then resend it. An Admin can bring another person in earlier.
- Every action is written to the audit trail.
"""

from __future__ import annotations

import copy
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

from fastapi import HTTPException
from sqlalchemy import or_, select, true
from sqlalchemy.orm import Session, selectinload

from app.core.access import IT_ADMIN_DEPARTMENT, can_write, is_admin, is_it_admin
from app.models.approval import APPROVAL_TYPES, ApprovalQuotation, ApprovalRequest, ApprovalRule, ApprovalStep
from app.models.asset import Asset
from app.models.user import User
from app.models.vendor import Vendor
from app.services import notifications as mailer
from app.services.app_settings import get_setting, put_setting
from app.services.audit_trail import jsonable, log_event
from app.services.references import reference_no
from app.core.config import get_settings as env_settings

IST = timezone(timedelta(hours=5, minutes=30))
SETTING_KEY = "approvals"
DEFAULT_SETTINGS: dict[str, Any] = {
    # Off: IT disposes of an asset directly. On: Dispose asset needs an approved disposal
    # request first (raised from Approvals).
    "require_disposal_approval": False,
    # Tell the requester when a step passes its deadline without a decision.
    "reminders_enabled": True,
    # Off: nobody acts on a request they raised. On only by an Admin's explicit choice.
    "allow_self_approval": False,
    # On: a purchase needs vendor quotations recorded, and one chosen, before it goes for approval.
    "require_quotation": True,
}
EDITABLE = {"DRAFT", "SENT_BACK"}
# Requests that buy something: quotations are collected, and an order is placed once approved.
BUYS = {"PROCUREMENT"}
OPEN = {"DRAFT", "PENDING", "SENT_BACK"}
TYPE_LABELS = {"PROCUREMENT": "Procurement", "REPLACEMENT": "Replacement", "DISPOSAL": "Disposal", "OTHER": "Other"}


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def add_working_days(start: datetime, days: int) -> datetime:
    """Move forward this many working days (Monday to Friday, IST), keeping the time of day.

    The result is always a working day, so a deadline that would fall on a weekend moves to Monday.
    """

    def working(moment: datetime) -> bool:
        return moment.weekday() < 5

    local = start.astimezone(IST)
    added = 0
    while added < days:
        local += timedelta(days=1)
        if working(local):
            added += 1
    while not working(local):
        local += timedelta(days=1)
    return local.astimezone(timezone.utc)


def _bad(detail: str, status: int = 400) -> HTTPException:
    return HTTPException(status_code=status, detail=detail)


# ------------------------------------------------------------------------ settings


def get_settings_(db: Session) -> dict[str, Any]:
    return get_setting(db, SETTING_KEY, DEFAULT_SETTINGS)


def save_settings(db: Session, values: dict[str, Any], by: str) -> dict[str, Any]:
    clean = copy.deepcopy(DEFAULT_SETTINGS)
    clean["require_disposal_approval"] = bool(values.get("require_disposal_approval", False))
    clean["reminders_enabled"] = bool(values.get("reminders_enabled", True))
    clean["allow_self_approval"] = bool(values.get("allow_self_approval", False))
    clean["require_quotation"] = bool(values.get("require_quotation", True))
    put_setting(db, SETTING_KEY, clean, by)
    log_event(db, "SETTINGS_CHANGED", entity_type="setting", scope=("setting", None), summary="Changed approval settings", performed_by=by)
    db.commit()
    return clean


# --------------------------------------------------------------------------- rules


def _check_type(request_type: str) -> None:
    if request_type == "REPLACEMENT":
        raise _bad("A replacement needs no approval. Replace the item directly; to buy the new one, raise a Procurement request.")
    if request_type not in APPROVAL_TYPES:
        raise _bad("The request type must be procurement, disposal or other")


def _step_ids(step: dict[str, Any]) -> list[int]:
    """Approvers of a stored rule step. Older rules kept backups apart; they are approvers too."""
    return list(dict.fromkeys(int(u) for u in [*(step.get("approver_user_ids") or []), *(step.get("backup_user_ids") or [])]))


def _rule_dict(row: ApprovalRule) -> dict[str, Any]:
    return {
        "id": row.id,
        "request_type": row.request_type,
        "name": row.name,
        "steps": [
            {"label": s["label"], "approver_user_ids": _step_ids(s), "time_limit_days": int(s.get("time_limit_days") or 2)}
            for s in row.steps
        ],
        "active": row.active,
    }


def effective_rules(db: Session) -> list[dict[str, Any]]:
    """The saved chains. There are no built-in ones: nothing is assumed about who approves."""
    rows = db.query(ApprovalRule).order_by(ApprovalRule.request_type, ApprovalRule.id).all()
    return [_rule_dict(r) for r in rows]


def can_decide(user: User) -> bool:
    """An approver must be active and have write access to Approvals (an Admin has all access)."""
    return bool(user.is_active) and (is_admin(user) or can_write(user, "approvals"))


def _describe(db: Session, rules: list[dict[str, Any]]) -> list[dict[str, Any]]:
    ids = {u for r in rules for s in r["steps"] for u in s["approver_user_ids"]}
    names = dict(db.query(User.id, User.full_name).filter(User.id.in_(ids)).all()) if ids else {}
    return [
        {
            "type": TYPE_LABELS.get(r["request_type"], r["request_type"]),
            "name": r["name"],
            "active": r["active"],
            "steps": [
                {"label": s["label"], "approvers": [names.get(i, f"user {i}") for i in s["approver_user_ids"]], "time_limit_days": s["time_limit_days"]}
                for s in r["steps"]
            ],
        }
        for r in rules
    ]


def save_rules(db: Session, rules: list[dict[str, Any]], by: str) -> list[dict[str, Any]]:
    users = {u.id: u for u in db.query(User).filter(User.is_active.is_(True))}
    clean: list[ApprovalRule] = []
    active_types: set[str] = set()
    for raw in rules:
        request_type = str(raw.get("request_type") or "").upper()
        _check_type(request_type)
        name = str(raw.get("name") or "").strip() or TYPE_LABELS[request_type]
        if raw.get("min_amount") not in (None, "") or raw.get("max_amount") not in (None, ""):
            raise _bad(f"{name}: approval does not depend on the amount, so an amount range cannot be set")
        if str(raw.get("department") or "").strip():
            raise _bad(f"{name}: one chain applies to every requester, so a department cannot be set")
        steps_in = raw.get("steps") or []
        if not steps_in:
            raise _bad(f"{name}: add at least one approval step")
        steps = []
        for index, step in enumerate(steps_in, start=1):
            label = str(step.get("label") or "").strip() or f"Step {index}"
            ids = _step_ids(step)
            if not ids:
                raise _bad(f"{name}, {label}: choose at least one approver")
            if set(ids) - set(users):
                raise _bad(f"{name}, {label}: approvers must be active user accounts")
            blocked = [users[i].full_name for i in ids if not can_decide(users[i])]
            if blocked:
                raise _bad(
                    f"{name}, {label}: {', '.join(blocked)} cannot approve requests yet. "
                    "Give them write access to Approvals in Settings > Users first"
                )
            days = int(step.get("time_limit_days") or 2)
            if not 1 <= days <= 30:
                raise _bad(f"{name}, {label}: the time limit must be 1 to 30 working days")
            steps.append({"label": label, "approver_user_ids": ids, "time_limit_days": days})
        active = bool(raw.get("active", True))
        if active:
            if request_type in active_types:
                raise _bad(f"Only one active chain can exist for {TYPE_LABELS[request_type].lower()} requests")
            active_types.add(request_type)
        clean.append(ApprovalRule(request_type=request_type, name=name, department=None, min_amount=None, max_amount=None, steps=steps, active=active, updated_by=by))
    before = _describe(db, effective_rules(db))
    # Requests keep a copy of the chain they were submitted with, so replacing rules is safe.
    db.query(ApprovalRule).delete(synchronize_session=False)
    db.add_all(clean)
    db.flush()
    after = _describe(db, effective_rules(db))
    parts = []
    for r in after:
        chain = " -> ".join(s["label"] + ": " + ", ".join(s["approvers"]) for s in r["steps"])
        parts.append(r["type"] + " (" + chain + ")")
    spelled = "; ".join(parts)
    log_event(
        db, "APPROVAL_RULES_CHANGED", entity_type="setting", scope=("setting", None),
        summary=f"Saved {len(clean)} approval chain(s): {spelled or 'none'}", details={"before": before, "after": after}, performed_by=by,
    )
    db.commit()
    return effective_rules(db)


def pick_rule(db: Session, request_type: str) -> dict[str, Any]:
    """The active chain for this kind of request. Without one the request cannot be sent."""
    for rule in effective_rules(db):
        if rule["request_type"] == request_type and rule.get("active", True):
            return rule
    raise _bad(
        f"No approval chain is set up for {TYPE_LABELS[request_type].lower()} requests yet. "
        "An Admin must choose the approvers in Settings > Approval rules before it can be sent.",
        409,
    )


def _check_chain(db: Session, rule: dict[str, Any]) -> None:
    for step in rule["steps"]:
        if not [u for u in _users(db, step["approver_user_ids"]) if can_decide(u)]:
            raise _bad(
                f"{step['label']} has no active approver with Approvals access. "
                "An Admin must update the chain in Settings > Approval rules.",
                409,
            )


# ------------------------------------------------------------------------- helpers


def _users(db: Session, ids: list[int]) -> list[User]:
    return db.query(User).filter(User.id.in_(ids), User.is_active.is_(True)).all() if ids else []


def _ids_of_step(step: ApprovalStep) -> list[int]:
    return list(dict.fromkeys([*(step.approver_user_ids or []), *(step.backup_user_ids or [])]))


def step_actors(db: Session, step: ApprovalStep) -> list[User]:
    """Everyone who can decide the step: the named approvers who still have approval access."""
    ids = _ids_of_step(step)
    order = {uid: i for i, uid in enumerate(ids)}
    return sorted((u for u in _users(db, ids) if can_decide(u)), key=lambda u: order[u.id])


def self_approval_allowed(db: Session) -> bool:
    return bool(get_settings_(db)["allow_self_approval"])


def _eligible(db: Session, user: User, step: ApprovalStep) -> bool:
    """Whether this person is one of the named approvers of the step, whatever its status."""
    return user.id in _ids_of_step(step) and can_decide(user)


def may_act(db: Session, user: User, step: ApprovalStep) -> bool:
    return step.status == "PENDING" and _eligible(db, user, step)


def _already_decided(db: Session, req: ApprovalRequest, user: User) -> str | None:
    """In plain words, when someone else already decided a step this person could have decided."""
    words = {"APPROVED": "approved", "REJECTED": "rejected", "SENT_BACK": "sent back"}
    mine = [
        s for s in req.steps
        if s.round == req.round and s.status in words and s.acted_at is not None and _eligible(db, user, s)
    ]
    if not mine:
        return None
    step = max(mine, key=lambda s: s.acted_at)
    return f"{step.label} was already {words[step.status]} by {step.acted_by_name or 'another approver'}"


ORDER_DEPARTMENT = IT_ADMIN_DEPARTMENT


def can_place_order(user: User) -> bool:
    """Only people of the IT Admin department place orders. The Admin role alone is not enough."""
    return is_it_admin(user)


def ensure_can_raise(user: User, request_type: str) -> None:
    """A Procurement request is raised by IT Admin department users only. The saved department decides:
    not the role name, not the Admin role and nothing the browser sends. Other kinds follow Approvals write."""
    if str(request_type or "").upper() in BUYS and not is_it_admin(user):
        raise _bad("Only IT Admin users can raise a Procurement request", 403)


def visible_clause(user: User):
    """The SQL form of can_view, for lists: the same rule, so a list never shows what the detail page would refuse.

    The caller already needs Approvals read, which is what opens the other kinds of request.
    """
    if is_admin(user):
        return true()
    on_chain = ApprovalRequest.id.in_(
        select(ApprovalStep.request_id).where(
            or_(ApprovalStep.approver_user_ids.contains([user.id]), ApprovalStep.backup_user_ids.contains([user.id]))
        )
    )
    parts = [ApprovalRequest.request_type.notin_(tuple(BUYS)), ApprovalRequest.requested_by_user_id == user.id, on_chain]
    if is_it_admin(user):
        parts.append(ApprovalRequest.request_type.in_(tuple(BUYS)))
    return or_(*parts)


def _order_team(db: Session) -> list[User]:
    return db.query(User).filter(User.department == ORDER_DEPARTMENT, User.is_active.is_(True)).all()


def current_step(req: ApprovalRequest) -> ApprovalStep | None:
    return next((s for s in req.steps if s.round == req.round and s.status == "PENDING"), None)


def load(db: Session, request_id: int, *, lock: bool = False) -> ApprovalRequest:
    query = db.query(ApprovalRequest).options(selectinload(ApprovalRequest.steps)).filter(ApprovalRequest.id == request_id)
    if lock:
        query = query.with_for_update()
    req = query.first()
    if req is None:
        raise _bad("Approval request not found", 404)
    return req


def can_view(db: Session, user: User, req: ApprovalRequest, *, module_read: bool) -> bool:
    """Who may open a request. Seeing a request never lets anyone decide it: that is may_act, stage by stage.

    The requester, an Admin and the people named on the chain the request was sent with (any stage, so
    Operations, Accounts or HR alike) can always open it. Past that, a Procurement request is open to the
    IT Admin department only, whatever other access a user has: being in Operations, Accounts or HR is not
    enough. The other kinds of request stay open to anyone who can read Approvals.
    """
    if is_admin(user) or req.requested_by_user_id == user.id:
        return True
    if any(user.id in _ids_of_step(s) for s in req.steps):
        return True
    if req.request_type in BUYS:
        return is_it_admin(user)
    return module_read


def _log(
    db: Session,
    req: ApprovalRequest,
    action: str,
    summary: str,
    by: str | None,
    *,
    reason: str | None = None,
    field_changes: list[dict[str, Any]] | None = None,
) -> None:
    log_event(
        db,
        action,
        entity_type="approval",
        entity_id=req.id,
        scope=("asset", req.asset_id) if req.asset_id else ("approval", req.id),
        asset_id=req.asset_id,
        summary=summary,
        reason=reason,
        reference_no=req.reference_no,
        performed_by=by,
        details={"status": req.status, "type": req.request_type},
        field_changes=field_changes,
    )


def _facts(req: ApprovalRequest, chosen: ApprovalQuotation | None) -> str:
    """The lines of an approval email that have something to say."""
    lines = [f"Reference: {req.reference_no}", f"Title: {req.title}"]
    if req.asset:
        lines.append(f"Asset: {req.asset.asset_code}")
    if chosen is not None:
        lines.append(f"Recommended quotation: {chosen.vendor_name}, {chosen.currency} {chosen.amount:,.2f}")
    if req.estimated_cost is not None:
        lines.append(f"Estimated cost: {req.currency} {req.estimated_cost:,.2f}")
    return "\n".join(lines)


def approval_link(req: ApprovalRequest) -> str:
    """Address of the request page. Set APP_BASE_URL in backend/.env for a full link."""
    base = (env_settings().app_base_url or "").strip().rstrip("/")
    return f"{base}/approvals/{req.id}"


def _notify(db: Session, req: ApprovalRequest, code: str, people: list[User], **extra: Any) -> None:
    emails = sorted({u.email for u in people if u.email})
    if not emails:
        return
    chosen = selected_quotation(req) if req.request_type in BUYS else None
    context = {
        "reference": req.reference_no,
        "request_type": TYPE_LABELS[req.request_type],
        "title": req.title,
        "requested_by": req.requested_by_name,
        "estimated_cost": f"{req.currency} {req.estimated_cost:,.2f}" if req.estimated_cost is not None else "not given",
        "quotation": f"{chosen.vendor_name}, {chosen.currency} {chosen.amount:,.2f}" if chosen else "none",
        "facts": _facts(req, chosen),
        "asset_code": req.asset.asset_code if req.asset else "",
        "company_name": mailer.smtp_settings(db).get("company_name") or "",
        "link": approval_link(req),
        "note": "",
        **extra,
    }
    subject, body = mailer.rendered(db, code, context)
    mailer.queue(db, subject=subject, body=body, to=emails, template_code=code, kind="ORIGINAL", reference_no=req.reference_no, related_type="approval", related_id=req.id, asset_id=req.asset_id, created_by="System")


# ------------------------------------------------------------------------- actions


def _validate(db: Session, data: dict[str, Any], request_type: str) -> None:
    if not (data.get("details") or "").strip():
        raise _bad("Give the reason for this request")
    if request_type == "OTHER":
        if data.get("asset_id") and db.get(Asset, data["asset_id"]) is None:
            raise _bad("Asset not found", 404)
        return
    if request_type == "PROCUREMENT":
        if not (data.get("item_description") or "").strip():
            raise _bad("Describe the item to buy")
        if not data.get("quantity"):
            raise _bad("Enter the quantity")
        # With quotations required the cost comes from the chosen quotation instead.
        if not get_settings_(db)["require_quotation"] and (
            data.get("estimated_cost") is None or Decimal(str(data["estimated_cost"])) <= 0
        ):
            raise _bad("Enter the estimated cost")
    else:
        if not data.get("asset_id"):
            raise _bad(f"Choose the asset for this {TYPE_LABELS[request_type].lower()} request")
        asset = db.get(Asset, data["asset_id"])
        if asset is None:
            raise _bad("Asset not found", 404)
        if asset.status == "DUMPED":
            raise _bad("This asset is already disposed")


def create_request(db: Session, data: dict[str, Any], user: User) -> ApprovalRequest:
    request_type = str(data.get("request_type") or "").upper()
    _check_type(request_type)
    ensure_can_raise(user, request_type)
    if data.get("asset_id") and db.get(Asset, data["asset_id"]) is None:
        raise _bad("Asset not found", 404)
    req = ApprovalRequest(
        request_type=request_type,
        status="DRAFT",
        title=data["title"].strip(),
        department=user.department,
        details=(data.get("details") or "").strip() or None,
        asset_id=data.get("asset_id"),
        item_description=(data.get("item_description") or "").strip() or None,
        specifications=(data.get("specifications") or "").strip() or None,
        quantity=data.get("quantity"),
        estimated_cost=data.get("estimated_cost"),
        currency=(data.get("currency") or "INR").upper(),
        vendor_ids=list(dict.fromkeys(data.get("vendor_ids") or [])) or None,
        requested_by_user_id=user.id,
        requested_by_name=user.full_name,
        requested_by_email=user.email,
    )
    db.add(req)
    db.flush()
    req.reference_no = reference_no("approval", req.id)
    _log(db, req, "APPROVAL_CREATED", f"{TYPE_LABELS[request_type]} request {req.reference_no} drafted: {req.title}", user.full_name)
    db.commit()
    return load(db, req.id)


FIELDS = ("title", "details", "asset_id", "item_description", "specifications", "quantity", "estimated_cost", "currency", "vendor_ids")


def update_request(db: Session, req: ApprovalRequest, data: dict[str, Any], user: User) -> ApprovalRequest:
    if req.requested_by_user_id != user.id:
        raise _bad("Only the requester can change this request", 403)
    if req.status not in EDITABLE:
        raise _bad("An approved or submitted request is locked. Raise a new request for a change.")
    before = {key: jsonable(getattr(req, key)) for key in FIELDS}
    for key in FIELDS:
        if key in data:
            value = data[key]
            if isinstance(value, str):
                value = value.strip() or None
            setattr(req, key, value)
    if not req.title:
        raise _bad("Title is required")
    changes = []
    for key in FIELDS:
        if key not in data:
            continue
        new = jsonable(getattr(req, key))
        if before[key] != new:
            changes.append({"entity": "approval", "id": req.id, "field": key, "old": before[key], "new": new})
    _log(db, req, "APPROVAL_EDITED", f"{req.reference_no} edited", user.full_name, field_changes=changes or None)
    db.commit()
    return load(db, req.id)


def submit(db: Session, req: ApprovalRequest, user: User) -> ApprovalRequest:
    if req.requested_by_user_id != user.id:
        raise _bad("Only the requester can submit this request", 403)
    ensure_can_raise(user, req.request_type)
    if req.status not in EDITABLE:
        raise _bad("Only a draft or sent-back request can be submitted")
    _validate(db, {k: getattr(req, k) for k in FIELDS}, req.request_type)
    if req.request_type == "DISPOSAL":
        clash = (
            db.query(ApprovalRequest)
            .filter(
                ApprovalRequest.asset_id == req.asset_id,
                ApprovalRequest.request_type == "DISPOSAL",
                ApprovalRequest.status.in_(("PENDING", "APPROVED")),
                ApprovalRequest.id != req.id,
            )
            .first()
        )
        if clash:
            raise _bad(f"This asset already has disposal request {clash.reference_no}")
    # The chain follows the requester's department as it is now.
    requester = db.get(User, req.requested_by_user_id) if req.requested_by_user_id else None
    req.department = (requester.department if requester else None) or req.department
    if req.request_type in BUYS:
        chosen = selected_quotation(req)
        if get_settings_(db)["require_quotation"]:
            if not req.quotations:
                raise _bad("Record at least one vendor quotation before sending this for approval")
            if chosen is None:
                raise _bad("Choose the quotation you recommend before sending this for approval")
    rule = pick_rule(db, req.request_type)
    _check_chain(db, rule)
    req.round += 1
    req.rule_id = rule.get("id")
    req.rule_snapshot = copy.deepcopy(rule)
    started = now_utc()
    for number, step in enumerate(rule["steps"], start=1):
        db.add(
            ApprovalStep(
                request_id=req.id,
                round=req.round,
                step_no=number,
                label=step["label"],
                approver_user_ids=_step_ids(step),
                backup_user_ids=[],
                time_limit_days=int(step.get("time_limit_days") or 2),
                status="PENDING" if number == 1 else "WAITING",
                due_at=add_working_days(started, int(step.get("time_limit_days") or 2)) if number == 1 else None,
            )
        )
    req.status = "PENDING"
    req.current_step = 1
    req.submitted_at = started
    db.flush()
    db.refresh(req)
    _log(db, req, "APPROVAL_SUBMITTED", f"{req.reference_no} submitted to {rule['name']} ({len(rule['steps'])} step(s))", user.full_name)
    step = current_step(req)
    _notify(db, req, "APPROVAL_REQUEST", step_actors(db, step), step_label=step.label, due=_ist(step.due_at))
    db.commit()
    return load(db, req.id)


def _ist(value: datetime | None) -> str:
    return value.astimezone(IST).strftime("%d/%m/%Y %H:%M IST") if value else ""


def act(db: Session, req: ApprovalRequest, user: User, decision: str, comment: str | None) -> ApprovalRequest:
    if req.status != "PENDING":
        taken = _already_decided(db, req, user)
        raise _bad(taken, 409) if taken else _bad("This request is not waiting for approval")
    if req.requested_by_user_id == user.id and not get_settings_(db)["allow_self_approval"]:
        raise _bad("You cannot approve, reject or send back your own request", 403)
    step = current_step(req)
    if step is None or not may_act(db, user, step):
        taken = _already_decided(db, req, user)
        raise _bad(taken, 409) if taken else _bad("This step is not waiting for you", 403)
    comment = (comment or "").strip() or None
    if decision == "REJECTED" and not comment:
        raise _bad("Give the reason for rejecting this request")
    if decision == "SENT_BACK" and not comment:
        raise _bad("Give the requester the correction instructions for sending this back")
    step.status = decision
    step.acted_by_user_id = user.id
    step.acted_by_name = user.full_name
    step.acted_at = now_utc()
    step.comment = comment
    requester = _users(db, [req.requested_by_user_id])
    if decision == "APPROVED":
        following = next((s for s in req.steps if s.round == req.round and s.step_no == step.step_no + 1), None)
        if following is not None:
            following.status = "PENDING"
            following.due_at = add_working_days(now_utc(), following.time_limit_days)
            req.current_step = following.step_no
            _log(db, req, "APPROVAL_STEP_APPROVED", f"{step.label} approved {req.reference_no}", user.full_name, reason=comment)
            db.flush()
            _notify(db, req, "APPROVAL_REQUEST", step_actors(db, following), step_label=following.label, due=_ist(following.due_at))
        else:
            req.status = "APPROVED"
            req.decided_at = now_utc()
            req.current_step = None
            _log(db, req, "APPROVAL_APPROVED", f"{req.reference_no} approved (final step: {step.label})", user.full_name, reason=comment)
            buys = req.request_type in BUYS
            recipients = list({u.id: u for u in [*requester, *(_order_team(db) if buys else [])]}.values())
            _notify(
                db, req, "APPROVAL_DECISION", recipients, decision="approved", decided_by=user.full_name, comment=comment or "",
                note="IT Admin can now place the order from the request page." if buys else "",
            )
    else:
        for later in req.steps:
            if later.round == req.round and later.status == "WAITING":
                later.status = "CANCELLED"
        req.status = decision
        req.current_step = None
        if decision == "REJECTED":
            req.decided_at = now_utc()
        word = "rejected" if decision == "REJECTED" else "sent back"
        _log(db, req, f"APPROVAL_{decision}", f"{req.reference_no} {word} by {step.label}", user.full_name, reason=comment)
        _notify(db, req, "APPROVAL_DECISION", requester, decision=word, decided_by=user.full_name, comment=comment or "")
    db.commit()
    return load(db, req.id)


def send_quotation(db: Session, req: ApprovalRequest, user: User, *, commit: bool = True) -> list:
    from app.routers.email import ComposeRequest, compose_vendor_emails

    if req.request_type not in BUYS or req.status not in EDITABLE:
        raise _bad("Quotations are asked for while a purchase request is still being prepared")
    if req.requested_by_user_id != user.id:
        raise _bad("Only the requester can ask vendors for quotations", 403)
    if not req.vendor_ids:
        raise _bad("Choose the vendors on the request first")
    rows = compose_vendor_emails(
        db,
        ComposeRequest(
            template_code="QUOTATION_REQUEST",
            vendor_ids=req.vendor_ids,
            item_description=req.item_description or req.title,
            specifications=req.specifications,
            quantity=req.quantity,
            related_type="approval",
            related_id=req.id,
        ),
        sender_name=user.full_name,
        sender_email=user.email,
        sender_user_id=user.id,
        reference=req.reference_no,
    )
    req.quotation_requested_at = now_utc()
    _log(db, req, "QUOTATION_REQUESTED", f"Quotation request for {req.reference_no} queued to {len(rows)} vendor(s)", user.full_name)
    if commit:
        db.commit()
    return rows


# ----------------------------------------------------------------- quotations


def selected_quotation(req: ApprovalRequest) -> ApprovalQuotation | None:
    return next((q for q in req.quotations if q.id == req.selected_quotation_id), None)


def _require_open_purchase(req: ApprovalRequest, user: User) -> None:
    if req.request_type not in BUYS:
        raise _bad("Quotations apply to purchase requests")
    if req.requested_by_user_id != user.id:
        raise _bad("Only the requester can change the quotations", 403)
    if req.status not in EDITABLE:
        raise _bad("The quotations are locked once the request is sent for approval")


def add_quotation(db: Session, req: ApprovalRequest, data: dict[str, Any], user: User) -> ApprovalQuotation:
    _require_open_purchase(req, user)
    amount = data.get("amount")
    if amount is None or Decimal(str(amount)) < 0:
        raise _bad("Enter the quoted amount")
    vendor_id = data.get("vendor_id")
    vendor = db.get(Vendor, vendor_id) if vendor_id else None
    if vendor_id and vendor is None:
        raise _bad("Vendor not found", 404)
    name = (vendor.name if vendor else (data.get("vendor_name") or "")).strip()
    if not name:
        raise _bad("Choose the vendor or type its name")
    row = ApprovalQuotation(
        request_id=req.id,
        vendor_id=vendor.id if vendor else None,
        vendor_name=name[:255],
        amount=Decimal(str(amount)),
        currency=(data.get("currency") or req.currency or "INR").upper()[:3],
        valid_until=data.get("valid_until"),
        delivery_days=data.get("delivery_days"),
        notes=(data.get("notes") or "").strip() or None,
        recorded_by=user.full_name,
    )
    db.add(row)
    db.flush()
    # The only quotation so far is the natural choice; the requester can change it.
    changes = [
        {"entity": "quotation", "id": row.id, "field": "vendor_name", "old": None, "new": row.vendor_name},
        {"entity": "quotation", "id": row.id, "field": "amount", "old": None, "new": jsonable(row.amount)},
        {"entity": "quotation", "id": row.id, "field": "currency", "old": None, "new": row.currency},
    ]
    if req.selected_quotation_id is None:
        req.selected_quotation_id = row.id
        changes.extend(_selection_changes(None, row))
    _log(
        db, req, "QUOTATION_RECORDED",
        f"Quotation from {row.vendor_name} for {row.amount} recorded on {req.reference_no}",
        user.full_name,
        field_changes=changes,
    )
    db.commit()
    return row


def remove_quotation(db: Session, req: ApprovalRequest, quotation_id: int, user: User) -> None:
    _require_open_purchase(req, user)
    row = next((q for q in req.quotations if q.id == quotation_id), None)
    if row is None:
        raise _bad("Quotation not found", 404)
    removed = {"vendor_name": row.vendor_name, "amount": jsonable(row.amount), "currency": row.currency}
    changes = [
        {"entity": "quotation", "id": row.id, "field": key, "old": value, "new": None}
        for key, value in removed.items()
    ]
    if req.selected_quotation_id == row.id:
        changes.extend(_selection_changes(row, None))
        req.selected_quotation_id = None
    req.quotations.remove(row)
    _log(
        db, req, "QUOTATION_REMOVED", f"Quotation from {row.vendor_name} removed from {req.reference_no}", user.full_name,
        field_changes=changes,
    )
    db.commit()


def _quote_values(row: ApprovalQuotation | None) -> dict[str, Any]:
    if row is None:
        return {"vendor_name": None, "amount": None, "currency": None}
    return {"vendor_name": row.vendor_name, "amount": jsonable(row.amount), "currency": row.currency}


def _selection_changes(previous: ApprovalQuotation | None, chosen: ApprovalQuotation | None) -> list[dict[str, Any]]:
    old, new = _quote_values(previous), _quote_values(chosen)
    record_id = chosen.id if chosen is not None else (previous.id if previous is not None else None)
    return [
        {"entity": "selected_quotation", "id": record_id, "field": key, "old": old[key], "new": new[key]}
        for key in ("vendor_name", "amount", "currency")
        if old[key] != new[key]
    ]


def select_quotation(db: Session, req: ApprovalRequest, quotation_id: int, user: User) -> None:
    _require_open_purchase(req, user)
    row = next((q for q in req.quotations if q.id == quotation_id), None)
    if row is None:
        raise _bad("Quotation not found", 404)
    previous = next((q for q in req.quotations if q.id == req.selected_quotation_id), None)
    req.selected_quotation_id = row.id
    _log(
        db, req, "QUOTATION_SELECTED",
        f"{row.vendor_name} ({row.amount}) recommended on {req.reference_no}",
        user.full_name,
        field_changes=_selection_changes(previous, row) or None,
    )
    db.commit()


# ---------------------------------------------------------------------- order


def place_order(db: Session, req: ApprovalRequest, user: User, order_reference: str, note: str | None) -> ApprovalRequest:
    """After approval, IT sends the requirement to the chosen vendor and records the order."""
    if req.request_type not in BUYS:
        raise _bad("Only purchase requests have an order")
    if not can_place_order(user):
        raise _bad("Only IT Admin users can place the order", 403)
    if req.status != "APPROVED":
        raise _bad("The order is placed once the request is approved")
    if req.order_placed_at is not None:
        raise _bad(f"The order was already placed ({req.order_reference})")
    order_reference = (order_reference or "").strip()
    if not order_reference:
        raise _bad("Enter the order (PO) number")
    chosen = selected_quotation(req)
    vendor = db.get(Vendor, chosen.vendor_id) if chosen and chosen.vendor_id else None
    sent = 0
    if vendor is not None:
        from app.routers.email import ComposeRequest, compose_vendor_emails

        rows = compose_vendor_emails(
            db,
            ComposeRequest(
                template_code="PURCHASE_ORDER",
                vendor_ids=[vendor.id],
                item_description=req.item_description or req.title,
                specifications=req.specifications,
                quantity=req.quantity,
                po_number=order_reference,
                total=f"{chosen.currency} {chosen.amount}",
                unit_price=(f"{chosen.currency} {(chosen.amount / req.quantity).quantize(Decimal('0.01'))}" if req.quantity else None),
                related_type="approval",
                related_id=req.id,
            ),
            sender_name=user.full_name,
            sender_email=user.email,
            sender_user_id=user.id,
            reference=req.reference_no,
        )
        sent = len(rows)
    req.order_placed_at = now_utc()
    req.order_reference = order_reference[:60]
    req.order_vendor_id = vendor.id if vendor else None
    req.order_note = (note or "").strip() or None
    req.ordered_by = user.full_name
    who = chosen.vendor_name if chosen else "the vendor"
    _log(
        db, req, "ORDER_PLACED",
        f"Order {req.order_reference} placed with {who} for {req.reference_no}" + ("" if sent else " (no vendor email was sent)"),
        user.full_name, reason=req.order_note,
        field_changes=[
            {"entity": "approval", "id": req.id, "field": "order_reference", "old": None, "new": req.order_reference},
            {"entity": "approval", "id": req.id, "field": "vendor", "old": None, "new": who},
        ],
    )
    db.commit()
    return load(db, req.id)


def stage_of(req: ApprovalRequest) -> tuple[str, str]:
    """(code, label) of where the request is, for the list and the detail page."""
    buys = req.request_type in BUYS
    if req.status in EDITABLE:
        if req.status == "SENT_BACK":
            return "SENT_BACK", "Sent back"
        if buys and (req.quotation_requested_at or req.quotations):
            return "QUOTING", "Collecting quotations"
        return "DRAFT", "Draft"
    if req.status == "PENDING":
        return "AWAITING_APPROVAL", "Awaiting approval"
    if req.status == "APPROVED" and buys:
        return ("ORDERED", "Order placed") if req.order_placed_at else ("ORDER_PENDING", "Approved: place the order")
    labels = {"APPROVED": "Approved", "REJECTED": "Rejected", "CANCELLED": "Cancelled", "COMPLETED": "Completed"}
    return req.status, labels.get(req.status, req.status.title())


def cancel(db: Session, req: ApprovalRequest, user: User, comment: str | None) -> ApprovalRequest:
    comment = (comment or "").strip()
    if not comment:
        raise _bad("Give a reason for cancelling")
    owner = req.requested_by_user_id == user.id
    if req.status in OPEN:
        if not (owner or is_admin(user)):
            raise _bad("Only the requester or an Admin can cancel this request", 403)
    elif req.status == "APPROVED":
        if not is_admin(user):
            raise _bad("Only an Admin can cancel an approved request", 403)
    else:
        raise _bad("This request is already closed")
    for step in req.steps:
        if step.round == req.round and step.status in ("PENDING", "WAITING"):
            step.status = "CANCELLED"
    req.status = "CANCELLED"
    req.current_step = None
    _log(db, req, "APPROVAL_CANCELLED", f"{req.reference_no} cancelled", user.full_name, reason=comment)
    db.commit()
    return load(db, req.id)


def complete(db: Session, req: ApprovalRequest, user: User, note: str | None) -> ApprovalRequest:
    if req.request_type in BUYS and not can_place_order(user):
        raise _bad("Only IT Admin users can complete a Procurement request", 403)
    if req.status != "APPROVED":
        raise _bad("Only an approved request can be marked completed")
    if req.request_type in BUYS and req.order_placed_at is None:
        raise _bad("Place the order with the vendor before completing this request")
    req.status = "COMPLETED"
    req.completed_at = now_utc()
    req.completion_note = (note or "").strip() or None
    _log(db, req, "APPROVAL_COMPLETED", f"{req.reference_no} completed", user.full_name, reason=req.completion_note)
    db.commit()
    return load(db, req.id)


def require_disposal_approval(db: Session, asset: Asset, performed_by: str) -> ApprovalRequest | None:
    """Dump needs an approved disposal request for this asset; using it completes the request."""
    if not get_settings_(db)["require_disposal_approval"]:
        return None
    req = (
        db.query(ApprovalRequest)
        .filter(
            ApprovalRequest.asset_id == asset.id,
            ApprovalRequest.request_type == "DISPOSAL",
            ApprovalRequest.status == "APPROVED",
        )
        .with_for_update()
        .first()
    )
    if req is None:
        raise _bad(
            "Marking this asset Disposed needs an approved disposal request. "
            "Raise one under Approvals; it can be dumped once the last approver signs off."
        )
    req.status = "COMPLETED"
    req.completed_at = now_utc()
    req.completion_note = "Asset dumped"
    _log(db, req, "APPROVAL_COMPLETED", f"{req.reference_no} completed: asset dumped", performed_by)
    return req


# ---------------------------------------------------------------------------- jobs


def process_due_steps(db: Session) -> int:
    """A step past its deadline tells the requester once. They can then resend the request."""
    if not get_settings_(db)["reminders_enabled"]:
        return 0
    now = now_utc()
    steps = (
        db.query(ApprovalStep)
        .filter(ApprovalStep.status == "PENDING", ApprovalStep.due_at <= now, ApprovalStep.reminded_at.is_(None))
        .with_for_update(skip_locked=True)
        .limit(100)
        .all()
    )
    changed = 0
    for step in steps:
        req = load(db, step.request_id)
        step.reminded_at = now
        _log(db, req, "APPROVAL_OVERDUE", f"{step.label} has not decided {req.reference_no} by its deadline; the requester was told", "System")
        _notify(db, req, "APPROVAL_OVERDUE", _users(db, [req.requested_by_user_id]), step_label=step.label, due=_ist(step.due_at))
        changed += 1
        db.commit()
    return changed


def resend(db: Session, req: ApprovalRequest, user: User) -> ApprovalRequest:
    """After the deadline the requester asks the approvers again, with a fresh deadline."""
    if req.status != "PENDING":
        raise _bad("Only a request that is waiting for approval can be resent")
    if req.requested_by_user_id != user.id and not is_admin(user):
        raise _bad("Only the person who raised the request can resend it", 403)
    step = current_step(req)
    if step is None or step.due_at is None or step.due_at > now_utc():
        raise _bad("The request can be resent once its approval deadline has passed")
    step.due_at = add_working_days(now_utc(), step.time_limit_days)
    step.reminded_at = None
    _log(db, req, "APPROVAL_RESENT", f"{req.reference_no} resent to {step.label}; new deadline {_ist(step.due_at)}", user.full_name)
    _notify(db, req, "APPROVAL_REQUEST", step_actors(db, step), step_label=step.label, due=_ist(step.due_at))
    db.commit()
    return load(db, req.id)


def reassign(db: Session, req: ApprovalRequest, admin: User, user_id: int, comment: str | None) -> ApprovalRequest:
    """An Admin brings one more person into the waiting step, at any time before the deadline too."""
    if not is_admin(admin):
        raise _bad("Only an Admin can reassign an approval", 403)
    if req.status != "PENDING":
        raise _bad("Only a request that is waiting for approval can be reassigned")
    step = current_step(req)
    if step is None:
        raise _bad("This request has no step waiting for approval")
    target = db.get(User, user_id)
    if target is None or not target.is_active:
        raise _bad("Choose an active user", 404)
    if not can_decide(target):
        raise _bad(f"{target.full_name} cannot approve requests yet. Give them write access to Approvals first")
    if target.id == req.requested_by_user_id and not get_settings_(db)["allow_self_approval"]:
        raise _bad("The requester cannot approve their own request")
    if target.id in _ids_of_step(step):
        raise _bad(f"{target.full_name} can already decide this step")
    step.approver_user_ids = [*_ids_of_step(step), target.id]
    comment = (comment or "").strip() or None
    _log(
        db, req, "APPROVAL_REASSIGNED",
        f"{step.label} of {req.reference_no} reassigned to {target.full_name} by {admin.full_name}",
        admin.full_name, reason=comment,
    )
    _notify(db, req, "APPROVAL_REASSIGNED", [target], step_label=step.label, due=_ist(step.due_at), assigned_by=admin.full_name, requested_by=req.requested_by_name)
    db.commit()
    return load(db, req.id)
