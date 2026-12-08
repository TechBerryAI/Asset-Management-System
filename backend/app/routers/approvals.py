"""Approval workflow API (plan item 9)."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import or_
from sqlalchemy.orm import Session, selectinload

from app.core.access import can_read, can_write, is_admin
from app.core.database import get_db
from app.core.deps import get_current_user, require_admin, require_read, require_write
from app.models.approval import ApprovalRequest, ApprovalStep
from app.models.audit_log import AuditLog
from app.models.files import StoredFile
from app.models.user import User
from app.models.vendor import Vendor
from app.services import approvals as svc
from app.services import file_store

router = APIRouter(prefix="/api", tags=["approvals"])


class StepOut(BaseModel):
    id: int
    round: int
    step_no: int
    label: str
    status: str
    approver_names: list[str]
    time_limit_days: int
    due_at: datetime | None = None
    reminded_at: datetime | None = None
    acted_by_name: str | None = None
    comment: str | None = None
    acted_at: datetime | None = None


class QuotationOut(BaseModel):
    id: int
    vendor_id: int | None = None
    vendor_name: str
    amount: Decimal
    currency: str
    valid_until: date | None = None
    delivery_days: int | None = None
    notes: str | None = None
    recorded_by: str | None = None
    created_at: datetime
    selected: bool = False


class QuotationIn(BaseModel):
    vendor_id: int | None = None
    vendor_name: str | None = Field(None, max_length=255)
    amount: Decimal = Field(ge=0, le=Decimal("9999999999"))
    valid_until: date | None = None
    delivery_days: int | None = Field(None, ge=0, le=730)
    notes: str | None = Field(None, max_length=2000)


class OrderIn(BaseModel):
    order_reference: str = Field(min_length=1, max_length=60)
    note: str | None = Field(None, max_length=2000)


class DocumentOut(BaseModel):
    id: int
    file_name: str
    content_type: str
    size_bytes: int
    checksum_sha256: str
    uploaded_by: str | None = None
    uploaded_at: datetime


class RequestOut(BaseModel):
    id: int
    reference_no: str | None = None
    request_type: str
    status: str
    title: str
    department: str | None = None
    details: str | None = None
    asset_id: int | None = None
    asset_code: str | None = None
    item_description: str | None = None
    specifications: str | None = None
    quantity: int | None = None
    estimated_cost: Decimal | None = None
    currency: str
    vendor_ids: list[int] = []
    rule_name: str | None = None
    current_step: int | None = None
    current_step_label: str | None = None
    round: int
    requested_by_user_id: int | None = None
    requested_by_name: str
    submitted_at: datetime | None = None
    decided_at: datetime | None = None
    completed_at: datetime | None = None
    completion_note: str | None = None
    created_at: datetime
    updated_at: datetime
    steps: list[StepOut] = []
    documents: list[DocumentOut] = []
    can_act: bool = False
    can_edit: bool = False
    # Purchases: quotations are collected, one is recommended, and an order follows approval.
    stage: str = ""
    stage_label: str = ""
    quotations: list[QuotationOut] = []
    selected_quotation_id: int | None = None
    quotation_requested_at: datetime | None = None
    order_placed_at: datetime | None = None
    order_reference: str | None = None
    order_vendor_name: str | None = None
    order_note: str | None = None
    ordered_by: str | None = None
    can_quote: bool = False
    can_order: bool = False
    can_complete: bool = False
    can_resend: bool = False
    can_reassign: bool = False
    quoted_amount: Decimal | None = None


class RequestIn(BaseModel):
    request_type: str
    title: str = Field(min_length=3, max_length=200)
    details: str | None = Field(None, max_length=4000)
    asset_id: int | None = None
    item_description: str | None = Field(None, max_length=300)
    specifications: str | None = Field(None, max_length=4000)
    quantity: int | None = Field(None, ge=1, le=100000)
    estimated_cost: Decimal | None = Field(None, ge=0, le=Decimal("9999999999"))
    currency: str = Field("INR", min_length=3, max_length=3)
    vendor_ids: list[int] = Field(default_factory=list, max_length=20)
    submit: bool = False


class RequestPatch(BaseModel):
    title: str | None = Field(None, min_length=3, max_length=200)
    details: str | None = Field(None, max_length=4000)
    asset_id: int | None = None
    item_description: str | None = Field(None, max_length=300)
    specifications: str | None = Field(None, max_length=4000)
    quantity: int | None = Field(None, ge=1, le=100000)
    estimated_cost: Decimal | None = Field(None, ge=0, le=Decimal("9999999999"))
    vendor_ids: list[int] | None = Field(None, max_length=20)


class Decision(BaseModel):
    comment: str | None = Field(None, max_length=2000)


class RuleStep(BaseModel):
    """One stage of a chain: the people who can decide it (all from the start; the first to act wins)."""

    model_config = ConfigDict(extra="forbid")

    label: str = Field(min_length=1, max_length=120)
    approver_user_ids: list[int] = Field(min_length=1)
    time_limit_days: int = Field(2, ge=1, le=30)


class RuleIn(BaseModel):
    """One chain for a kind of request. There is no amount range and no department: the same
    stages apply to every request of that kind."""

    model_config = ConfigDict(extra="forbid")

    id: int | None = None  # sent back by the editor; the rules are always saved as a whole
    request_type: str
    name: str = Field(min_length=1, max_length=120)
    steps: list[RuleStep] = Field(min_length=1, max_length=8)
    active: bool = True


class ReassignIn(BaseModel):
    user_id: int
    comment: str | None = Field(None, max_length=1000)


class SettingsIn(BaseModel):
    require_disposal_approval: bool = False
    reminders_enabled: bool = True
    allow_self_approval: bool = False
    require_quotation: bool = True


def _names(db: Session, ids: set[int]) -> dict[int, str]:
    if not ids:
        return {}
    return dict(db.query(User.id, User.full_name).filter(User.id.in_(ids)).all())


def _documents(db: Session, request_id: int) -> list[StoredFile]:
    return (
        db.query(StoredFile)
        .filter(StoredFile.entity_type == "approval", StoredFile.entity_id == request_id)
        .order_by(StoredFile.id)
        .all()
    )


def _not_self(db: Session, req: ApprovalRequest, user: User) -> bool:
    return req.requested_by_user_id != user.id or svc.self_approval_allowed(db)


def _out(db: Session, req: ApprovalRequest, user: User) -> RequestOut:
    ids: set[int] = set()
    for step in req.steps:
        ids |= set(step.approver_user_ids or []) | set(step.backup_user_ids or [])
    names = _names(db, ids)
    step_now = svc.current_step(req)
    stage = svc.stage_of(req)
    order_vendor = db.query(Vendor.name).filter(Vendor.id == req.order_vendor_id).scalar() if req.order_vendor_id else None
    return RequestOut(
        **{
            k: getattr(req, k)
            for k in RequestOut.model_fields
            if hasattr(req, k)
            and k not in ("steps", "vendor_ids", "can_act", "can_edit", "documents", "quotations", "stage", "stage_label", "can_quote", "can_order", "can_complete", "can_resend", "can_reassign", "quoted_amount")
        },
        documents=[DocumentOut.model_validate(d, from_attributes=True) for d in _documents(db, req.id)],
        asset_code=req.asset.asset_code if req.asset else None,
        vendor_ids=req.vendor_ids or [],
        rule_name=(req.rule_snapshot or {}).get("name"),
        current_step_label=step_now.label if step_now else None,
        steps=[
            StepOut(
                id=s.id,
                round=s.round,
                step_no=s.step_no,
                label=s.label,
                status=s.status,
                approver_names=[names[i] for i in svc._ids_of_step(s) if i in names],
                time_limit_days=s.time_limit_days,
                due_at=s.due_at,
                reminded_at=s.reminded_at,
                acted_by_name=s.acted_by_name,
                comment=s.comment,
                acted_at=s.acted_at,
            )
            for s in req.steps
        ],
        can_act=bool(step_now and _not_self(db, req, user) and svc.may_act(db, user, step_now)),
        can_edit=req.status in svc.EDITABLE and req.requested_by_user_id == user.id,
        stage=stage[0],
        stage_label=stage[1],
        quotations=[
            QuotationOut.model_validate(q, from_attributes=True).model_copy(update={"selected": q.id == req.selected_quotation_id})
            for q in req.quotations
        ],
        order_vendor_name=order_vendor,
        can_quote=req.request_type in svc.BUYS and req.status in svc.EDITABLE and req.requested_by_user_id == user.id,
        can_order=(
            req.request_type in svc.BUYS
            and req.status == "APPROVED"
            and req.order_placed_at is None
            and svc.can_place_order(user)
        ),
        # Mirrors the complete route: Approvals write, and for a purchase the IT Admin department once the order is placed.
        can_complete=(
            req.status == "APPROVED"
            and can_write(user, "approvals")
            and (svc.can_place_order(user) and req.order_placed_at is not None if req.request_type in svc.BUYS else True)
        ),
        quoted_amount=(svc.selected_quotation(req).amount if req.request_type in svc.BUYS and svc.selected_quotation(req) else None),
        can_resend=_overdue(req) and (req.requested_by_user_id == user.id or is_admin(user)),
        can_reassign=is_admin(user) and req.status == "PENDING",
    )


def _overdue(req: ApprovalRequest) -> bool:
    step = svc.current_step(req) if req.status == "PENDING" else None
    return step is not None and step.due_at is not None and step.due_at <= svc.now_utc()


def _visible(db: Session, user: User, request_id: int) -> ApprovalRequest:
    req = svc.load(db, request_id)
    if not svc.can_view(db, user, req, module_read=can_read(user, "approvals")):
        raise HTTPException(status_code=403, detail="You do not have access to this request.")
    return req


def _locked(db: Session, user: User, request_id: int) -> ApprovalRequest:
    """Load a request for a change (row-locked), refusing anyone who may not even open it. Opening it is
    never enough to change it: the service still checks the requester, the stage, the department."""
    req = svc.load(db, request_id, lock=True)
    if not svc.can_view(db, user, req, module_read=can_read(user, "approvals")):
        raise HTTPException(status_code=403, detail="You do not have access to this request.")
    return req


def _query(db: Session):
    return db.query(ApprovalRequest).options(selectinload(ApprovalRequest.steps), selectinload(ApprovalRequest.asset))


# ---------------------------------------------------------------------- lists


@router.get("/approvals", response_model=list[RequestOut])
def list_requests(
    status: str | None = Query(default=None),
    request_type: str | None = Query(default=None),
    q: str | None = Query(default=None),
    asset_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(require_read("approvals")),
):
    query = _query(db).filter(svc.visible_clause(user))
    if asset_id is not None:
        # The asset page lists the requests raised for that asset.
        query = query.filter(ApprovalRequest.asset_id == asset_id)
    if status:
        query = query.filter(ApprovalRequest.status == status.upper())
    if request_type:
        query = query.filter(ApprovalRequest.request_type == request_type.upper())
    if q and q.strip():
        like = f"%{q.strip()}%"
        query = query.filter(or_(ApprovalRequest.title.ilike(like), ApprovalRequest.reference_no.ilike(like)))
    rows = query.order_by(ApprovalRequest.updated_at.desc()).limit(500).all()
    return [_out(db, r, user) for r in rows]


@router.get("/approvals/mine", response_model=list[RequestOut])
def my_requests(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    rows = _query(db).filter(ApprovalRequest.requested_by_user_id == user.id).order_by(ApprovalRequest.updated_at.desc()).all()
    return [_out(db, r, user) for r in rows]


def _waiting(db: Session, user: User) -> list[ApprovalRequest]:
    pending = (
        _query(db)
        .join(ApprovalStep, ApprovalStep.request_id == ApprovalRequest.id)
        .filter(ApprovalRequest.status == "PENDING", ApprovalStep.status == "PENDING", ApprovalStep.round == ApprovalRequest.round)
        .order_by(ApprovalStep.due_at)
        .all()
    )
    out = []
    for req in dict.fromkeys(pending):
        step = svc.current_step(req)
        if step and _not_self(db, req, user) and svc.may_act(db, user, step):
            out.append(req)
    return out


@router.get("/approvals/waiting", response_model=list[RequestOut])
def waiting_for_me(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return [_out(db, r, user) for r in _waiting(db, user)]


@router.get("/approvals/waiting/count")
def waiting_count(db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> dict[str, int]:
    return {"count": len(_waiting(db, user))}


# --------------------------------------------------------------- rules/settings


@router.get("/approvals/rules")
def read_rules(db: Session = Depends(get_db), _: User = Depends(get_current_user)) -> list[dict[str, Any]]:
    return svc.effective_rules(db)


@router.put("/approvals/rules")
def write_rules(body: list[RuleIn], db: Session = Depends(get_db), user: User = Depends(require_admin)):
    return svc.save_rules(db, [r.model_dump() for r in body], user.full_name)


CONFIG_ACTIONS = ("APPROVAL_RULES_CHANGED",)


class ConfigChangeOut(BaseModel):
    id: int
    action: str
    summary: str | None = None
    actor_name: str | None = None
    created_at: datetime


@router.get("/approvals/config-history", response_model=list[ConfigChangeOut])
def config_history(db: Session = Depends(get_db), _: User = Depends(require_admin)):
    """Recent changes to the approval chains, newest first."""
    return (
        db.query(AuditLog)
        .filter(AuditLog.action.in_(CONFIG_ACTIONS))
        .order_by(AuditLog.id.desc())
        .limit(50)
        .all()
    )


@router.get("/approvals/approvers")
def approvers(db: Session = Depends(get_db), _: User = Depends(require_admin)) -> list[dict[str, Any]]:
    rows = db.query(User).filter(User.is_active.is_(True)).order_by(User.full_name).all()
    return [
        {"id": u.id, "name": u.full_name, "email": u.email, "role": u.role, "department": u.department, "can_approve": svc.can_decide(u)}
        for u in rows
    ]


@router.get("/settings/approvals")
def read_settings(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    return svc.get_settings_(db)


@router.put("/settings/approvals")
def write_settings(body: SettingsIn, db: Session = Depends(get_db), user: User = Depends(require_admin)):
    return svc.save_settings(db, body.model_dump(), user.full_name)


# --------------------------------------------------------------------- actions


@router.post("/approvals", response_model=RequestOut, status_code=201)
def create(body: RequestIn, db: Session = Depends(get_db), user: User = Depends(require_write("approvals"))):
    svc.ensure_can_raise(user, body.request_type)
    data = body.model_dump()
    submit_now = data.pop("submit")
    req = svc.create_request(db, data, user)
    if submit_now:
        req = svc.submit(db, req, user)
    return _out(db, req, user)


class EventOut(BaseModel):
    id: int
    action: str
    summary: str | None = None
    reason: str | None = None
    actor_name: str | None = None
    created_at: datetime


@router.get("/approvals/{request_id}/events", response_model=list[EventOut])
def request_events(request_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Everything recorded about this request: who did what, when, and why."""
    req = _visible(db, user, request_id)
    return db.query(AuditLog).filter(AuditLog.reference_no == req.reference_no).order_by(AuditLog.id).all()


@router.get("/approvals/{request_id}", response_model=RequestOut)
def detail(request_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return _out(db, _visible(db, user, request_id), user)


@router.put("/approvals/{request_id}", response_model=RequestOut)
def edit(request_id: int, body: RequestPatch, db: Session = Depends(get_db), user: User = Depends(require_write("approvals"))):
    req = _locked(db, user, request_id)
    return _out(db, svc.update_request(db, req, body.model_dump(exclude_unset=True), user), user)


@router.post("/approvals/{request_id}/submit", response_model=RequestOut)
def submit(request_id: int, db: Session = Depends(get_db), user: User = Depends(require_write("approvals"))):
    return _out(db, svc.submit(db, _locked(db, user, request_id), user), user)


@router.post("/approvals/{request_id}/approve", response_model=RequestOut)
def approve(request_id: int, body: Decision, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    req = _locked(db, user, request_id)
    out = _out(db, svc.act(db, req, user, "APPROVED", body.comment), user)
    _send_pending(db, request_id)
    return out


@router.post("/approvals/{request_id}/reject", response_model=RequestOut)
def reject(request_id: int, body: Decision, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return _out(db, svc.act(db, _locked(db, user, request_id), user, "REJECTED", body.comment), user)


@router.post("/approvals/{request_id}/send-back", response_model=RequestOut)
def send_back(request_id: int, body: Decision, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return _out(db, svc.act(db, _locked(db, user, request_id), user, "SENT_BACK", body.comment), user)


@router.post("/approvals/{request_id}/resend", response_model=RequestOut)
def resend(request_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return _out(db, svc.resend(db, _locked(db, user, request_id), user), user)


@router.post("/approvals/{request_id}/reassign", response_model=RequestOut)
def reassign(request_id: int, body: ReassignIn, db: Session = Depends(get_db), user: User = Depends(require_admin)):
    return _out(db, svc.reassign(db, _locked(db, user, request_id), user, body.user_id, body.comment), user)


@router.post("/approvals/{request_id}/cancel", response_model=RequestOut)
def cancel(request_id: int, body: Decision, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return _out(db, svc.cancel(db, _locked(db, user, request_id), user, body.comment), user)


@router.post("/approvals/{request_id}/complete", response_model=RequestOut)
def complete(request_id: int, body: Decision, db: Session = Depends(get_db), user: User = Depends(require_write("approvals"))):
    return _out(db, svc.complete(db, _locked(db, user, request_id), user, body.comment), user)


@router.post("/approvals/{request_id}/quotation", response_model=RequestOut)
def quotation(request_id: int, db: Session = Depends(get_db), user: User = Depends(require_write("approvals"))):
    """Email the chosen vendors a request for quotation (while the request is being prepared)."""
    req = _locked(db, user, request_id)
    svc.send_quotation(db, req, user)
    _send_pending(db, request_id)
    return _out(db, svc.load(db, request_id), user)


@router.post("/approvals/{request_id}/quotations", response_model=RequestOut, status_code=201)
def add_quotation(request_id: int, body: QuotationIn, db: Session = Depends(get_db), user: User = Depends(require_write("approvals"))):
    """Record a quotation received from a vendor."""
    req = _locked(db, user, request_id)
    svc.add_quotation(db, req, body.model_dump(), user)
    return _out(db, svc.load(db, request_id), user)


@router.delete("/approvals/{request_id}/quotations/{quotation_id}", response_model=RequestOut)
def remove_quotation(request_id: int, quotation_id: int, db: Session = Depends(get_db), user: User = Depends(require_write("approvals"))):
    req = _locked(db, user, request_id)
    svc.remove_quotation(db, req, quotation_id, user)
    return _out(db, svc.load(db, request_id), user)


@router.post("/approvals/{request_id}/quotations/{quotation_id}/select", response_model=RequestOut)
def select_quotation(request_id: int, quotation_id: int, db: Session = Depends(get_db), user: User = Depends(require_write("approvals"))):
    """Recommend this quotation: it is the one the approvers decide on."""
    req = _locked(db, user, request_id)
    svc.select_quotation(db, req, quotation_id, user)
    return _out(db, svc.load(db, request_id), user)


@router.post("/approvals/{request_id}/order", response_model=RequestOut)
def place_order(request_id: int, body: OrderIn, db: Session = Depends(get_db), user: User = Depends(require_write("approvals"))):
    """After approval: send the requirement to the chosen vendor and record the order."""
    req = _locked(db, user, request_id)
    svc.place_order(db, req, user, body.order_reference, body.note)
    _send_pending(db, request_id)
    return _out(db, svc.load(db, request_id), user)


def _send_pending(db: Session, request_id: int) -> None:
    """Vendor quotation emails go out straight away; internal notices go with the next job run."""
    from app.models.email import EmailOutbox
    from app.services import notifications as mailer

    rows = (
        db.query(EmailOutbox)
        .filter(
            EmailOutbox.related_type == "approval",
            EmailOutbox.related_id == request_id,
            EmailOutbox.status == "QUEUED",
            EmailOutbox.vendor_id.isnot(None),
        )
        .all()
    )
    for row in rows:
        mailer.send_now(db, row)


# ------------------------------------------------------------- supporting files

DOCUMENT_TYPES = {
    "application/pdf": (b"%PDF-",),
    "image/jpeg": (b"\xff\xd8\xff",),
    "image/png": (b"\x89PNG\r\n\x1a\n",),
}
MAX_DOCUMENTS = 10


@router.post("/approvals/{request_id}/documents", response_model=RequestOut, status_code=201)
def upload_document(
    request_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: User = Depends(require_write("approvals")),
):
    """Quotes, photos or reports that support a request. Only the requester adds them,
    and only while the request can still be changed."""
    req = _locked(db, user, request_id)
    if req.requested_by_user_id != user.id:
        raise HTTPException(status_code=403, detail="Only the requester can add documents")
    if req.status not in svc.EDITABLE:
        raise HTTPException(status_code=400, detail="Documents can be added while the request is a draft or sent back")
    if len(_documents(db, req.id)) >= MAX_DOCUMENTS:
        raise HTTPException(status_code=400, detail=f"At most {MAX_DOCUMENTS} documents per request")
    row = file_store.save_document(
        db,
        file,
        entity_type="approval",
        entity_id=req.id,
        uploaded_by=user.full_name,
        uploaded_by_email=user.email,
        allowed=DOCUMENT_TYPES,
    )
    db.flush()
    svc._log(db, req, "APPROVAL_DOCUMENT_ADDED", f"Document {row.file_name} added to {req.reference_no}", user.full_name)
    db.commit()
    return _out(db, svc.load(db, request_id), user)


@router.get("/approvals/{request_id}/documents/{file_id}")
def download_document(
    request_id: int, file_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)
):
    req = _visible(db, user, request_id)
    row = file_store.load(db, file_id)
    if row.entity_type != "approval" or row.entity_id != req.id:
        raise HTTPException(status_code=404, detail="Document not found")
    return Response(
        content=row.file_data,
        media_type=row.content_type,
        headers={
            "Content-Disposition": f'inline; filename="{row.file_name}"',
            "X-Checksum-SHA256": row.checksum_sha256,
        },
    )
