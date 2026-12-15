"""Vendor emails (plan item 3): repair requests, purchase emails, outbox, templates, SMTP settings."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, or_
from sqlalchemy.orm import Session, joinedload

from app.core.access import FORBIDDEN_IT_ADMIN, can_handle_photo_evidence, can_write, is_admin
from app.core.database import get_db
from app.core.deps import get_current_user, require_admin, require_read, require_write
from app.models.asset import Asset, AssetRepair
from app.models.email import EmailOutbox
from app.models.files import AssetInspection, StoredFile
from app.models.user import User
from app.models.vendor import Vendor
from app.services import notifications as mailer
from app.services.mail import MailError, send_message
from app.services.references import reference_no

router = APIRouter(prefix="/api", tags=["email"])


class OutboxOut(BaseModel):
    id: int
    reference_no: str | None = None
    template_code: str | None = None
    kind: str
    to_addrs: str
    cc_addrs: str | None = None
    subject: str
    body: str
    attachment_file_ids: list[int] = []
    related_type: str | None = None
    related_id: int | None = None
    asset_id: int | None = None
    vendor_id: int | None = None
    vendor_name: str | None = None
    parent_id: int | None = None
    status: str
    attempts: int
    last_error: str | None = None
    next_attempt_at: datetime | None = None
    sent_at: datetime | None = None
    expects_reply: bool
    reminder_count: int
    next_reminder_at: datetime | None = None
    replied_at: datetime | None = None
    replied_by: str | None = None
    escalated_at: datetime | None = None
    created_by: str | None = None
    created_at: datetime


class DraftAttachment(BaseModel):
    id: int
    label: str | None = None
    file_name: str


class Draft(BaseModel):
    template_code: str
    reference_no: str
    vendor_id: int | None = None
    vendor_name: str | None = None
    to: list[str]
    cc: list[str]
    allowed_to: list[str]
    subject: str
    body: str
    attachments: list[DraftAttachment] = []
    smtp_ready: bool


class SendRequest(BaseModel):
    vendor_id: int
    to: list[EmailStr]
    cc: list[EmailStr] = []
    subject: str = Field(min_length=3, max_length=300)
    body: str = Field(min_length=3, max_length=20000)
    attachment_file_ids: list[int] = []
    expects_reply: bool = True


class ComposeRequest(BaseModel):
    template_code: str
    vendor_ids: list[int] = Field(min_length=1, max_length=20)
    item_description: str = Field(min_length=2, max_length=300)
    specifications: str | None = Field(None, max_length=4000)
    quantity: int | None = Field(None, ge=1, le=100000)
    required_by: str | None = Field(None, max_length=40)
    po_number: str | None = Field(None, max_length=60)
    unit_price: str | None = Field(None, max_length=40)
    total: str | None = Field(None, max_length=40)
    promised_date: str | None = Field(None, max_length=40)
    related_type: str | None = Field(None, max_length=30)
    related_id: int | None = None
    send: bool = True


class TemplateIn(BaseModel):
    subject: str = Field(min_length=3, max_length=300)
    body: str = Field(min_length=3, max_length=20000)
    active: bool = True


class SmtpIn(BaseModel):
    host: str = Field(max_length=255)
    port: int = Field(ge=1, le=65535)
    use_tls: bool = True
    username: str = Field("", max_length=255)
    from_address: str = Field("", max_length=255)
    from_name: str = Field("", max_length=120)
    company_name: str = Field("", max_length=200)
    it_admin_email: str = Field("", max_length=255)
    default_reply_days: int = Field(2, ge=1, le=60)
    max_reminders: int = Field(2, ge=0, le=5)


class TestEmail(BaseModel):
    to: EmailStr


def _out(row: EmailOutbox, names: dict[int, str]) -> OutboxOut:
    return OutboxOut(
        **{k: getattr(row, k) for k in OutboxOut.model_fields if k not in ("vendor_name", "attachment_file_ids")},
        attachment_file_ids=row.attachment_file_ids or [],
        vendor_name=names.get(row.vendor_id) if row.vendor_id else None,
    )


def _outs(db: Session, rows: list[EmailOutbox]) -> list[OutboxOut]:
    ids = {r.vendor_id for r in rows if r.vendor_id}
    names = dict(db.query(Vendor.id, Vendor.name).filter(Vendor.id.in_(ids)).all()) if ids else {}
    return [_out(r, names) for r in rows]


def _repair(db: Session, repair_id: int) -> AssetRepair:
    repair = (
        db.query(AssetRepair)
        .options(joinedload(AssetRepair.asset).joinedload(Asset.asset_type))
        .filter(AssetRepair.id == repair_id)
        .first()
    )
    if repair is None:
        raise HTTPException(status_code=404, detail="Repair not found")
    return repair


def _vendor(db: Session, vendor_id: int | None, fallback_name: str | None = None) -> Vendor | None:
    if vendor_id:
        vendor = db.get(Vendor, vendor_id)
        if vendor is None:
            raise HTTPException(status_code=404, detail="Vendor not found")
        return vendor
    if fallback_name:
        return db.query(Vendor).filter(func.lower(Vendor.name) == fallback_name.strip().lower()).first()
    return None


def _repair_photos(db: Session, repair: AssetRepair) -> list[StoredFile]:
    inspection = (
        db.query(AssetInspection)
        .filter(AssetInspection.related_type == "repair", AssetInspection.related_id == repair.id)
        .first()
    ) or (
        db.query(AssetInspection)
        .filter(AssetInspection.asset_id == repair.asset_id, AssetInspection.stage == "REPAIR_DISPATCH")
        .order_by(AssetInspection.inspected_at.desc())
        .first()
    )
    if inspection is None:
        return []
    return (
        db.query(StoredFile)
        .filter(StoredFile.entity_type == "inspection", StoredFile.entity_id == inspection.id)
        .order_by(StoredFile.id)
        .all()
    )


def _allowed_to(vendor: Vendor | None) -> list[str]:
    if vendor is None:
        return []
    found = [vendor.repair_email, vendor.sales_email, vendor.email]
    return [a for a in dict.fromkeys(a.lower() for a in found if a)]


# --------------------------------------------------------------------- repairs


@router.get("/repairs/{repair_id}/email-draft", response_model=Draft)
def repair_email_draft(
    repair_id: int,
    vendor_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_write("repairs")),
):
    repair = _repair(db, repair_id)
    vendor = _vendor(db, vendor_id, repair.repair_vendor)
    # Condition photos are Admin / IT Admin evidence: anyone else is not shown them and cannot attach them.
    photos = _repair_photos(db, repair) if can_handle_photo_evidence(current_user) else []
    context = mailer.repair_context(db, repair, vendor, sender_name=current_user.full_name, photo_count=len(photos))
    subject, body = mailer.rendered(db, "REPAIR_REQUEST", context)
    to, cc = mailer.vendor_addresses(vendor, "repair") if vendor else ([], [])
    return Draft(
        template_code="REPAIR_REQUEST",
        reference_no=reference_no("repair", repair.id),
        vendor_id=vendor.id if vendor else None,
        vendor_name=vendor.name if vendor else repair.repair_vendor,
        to=to,
        cc=cc,
        allowed_to=_allowed_to(vendor),
        subject=subject,
        body=body,
        attachments=[DraftAttachment(id=p.id, label=p.label, file_name=p.file_name) for p in photos],
        smtp_ready=mailer.smtp_config(db).ready,
    )


@router.post("/repairs/{repair_id}/email", response_model=OutboxOut, status_code=201)
def email_repair_vendor(
    repair_id: int,
    body: SendRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_write("repairs")),
):
    repair = _repair(db, repair_id)
    vendor = _vendor(db, body.vendor_id)
    to, cc = mailer.check_recipients(db, vendor, body.to, body.cc)
    if body.attachment_file_ids and not can_handle_photo_evidence(current_user):
        raise HTTPException(status_code=403, detail=FORBIDDEN_IT_ADMIN)
    allowed_files = {p.id for p in _repair_photos(db, repair)}
    if set(body.attachment_file_ids) - allowed_files:
        raise HTTPException(status_code=400, detail="Only this repair's condition-check photos can be attached")
    row = mailer.queue(
        db,
        subject=body.subject,
        body=body.body,
        to=to,
        cc=cc,
        template_code="REPAIR_REQUEST",
        reference_no=reference_no("repair", repair.id),
        related_type="repair",
        related_id=repair.id,
        asset_id=repair.asset_id,
        vendor_id=vendor.id,
        attachment_file_ids=body.attachment_file_ids,
        expects_reply=body.expects_reply,
        created_by=current_user.full_name,
        created_by_email=current_user.email,
        created_by_user_id=current_user.id,
    )
    db.commit()
    row = mailer.send_now(db, row)
    return _outs(db, [row])[0]


@router.get("/repairs/{repair_id}/emails", response_model=list[OutboxOut])
def repair_emails(repair_id: int, db: Session = Depends(get_db), user: User = Depends(require_read("repairs"))):
    query = db.query(EmailOutbox).filter(EmailOutbox.related_type == "repair", EmailOutbox.related_id == repair_id)
    if not is_admin(user):
        query = query.filter(EmailOutbox.kind != "ALERT")  # a failure alert belongs to the person it was sent to
    return _outs(db, query.order_by(EmailOutbox.created_at.desc(), EmailOutbox.id.desc()).all())


@router.get("/vendors/{vendor_id}/emails", response_model=list[OutboxOut])
def vendor_emails(vendor_id: int, db: Session = Depends(get_db), user: User = Depends(require_read("vendors"))):
    query = db.query(EmailOutbox).filter(EmailOutbox.vendor_id == vendor_id)
    if not is_admin(user):
        query = query.filter(EmailOutbox.kind != "ALERT")
    return _outs(db, query.order_by(EmailOutbox.created_at.desc(), EmailOutbox.id.desc()).limit(500).all())


# ------------------------------------------------------------- purchase emails


PURCHASE_TEMPLATES = ("QUOTATION_REQUEST", "PURCHASE_ORDER", "DELIVERY_FOLLOWUP")


def compose_vendor_emails(
    db: Session,
    body: ComposeRequest,
    *,
    sender_name: str,
    sender_email: str | None,
    sender_user_id: int | None = None,
    reference: str | None = None,
) -> list[EmailOutbox]:
    """Queue one email per vendor. Shared with the approval workflow (quotation requests)."""
    if body.template_code not in PURCHASE_TEMPLATES:
        raise HTTPException(status_code=400, detail="Choose a quotation, purchase order or delivery template")
    rows: list[EmailOutbox] = []
    settings = mailer.smtp_settings(db)
    for vendor_id in dict.fromkeys(body.vendor_ids):
        vendor = _vendor(db, vendor_id)
        if vendor.status != "Active":
            raise HTTPException(status_code=400, detail=f"{vendor.name} is inactive")
        to, cc = mailer.vendor_addresses(vendor, "sales")
        if not to:
            raise HTTPException(status_code=400, detail=f"{vendor.name} has no sales or general email address")
        context: dict[str, Any] = {
            **body.model_dump(exclude={"vendor_ids", "template_code", "send", "related_type", "related_id"}),
            "reference": reference or "",
            "vendor_name": vendor.name,
            "contact_person": vendor.contact_person or "Sir/Madam",
            "sender_name": sender_name,
            "company_name": settings.get("company_name") or "",
        }
        context = {k: ("" if v is None else v) for k, v in context.items()}
        row_id = mailer.reserve_id(db)
        ref = reference or reference_no("purchase", body.related_id or row_id)
        context["reference"] = ref
        subject, text_body = mailer.rendered(db, body.template_code, context)
        row = mailer.queue(
            db,
            subject=subject,
            body=text_body,
            to=to,
            cc=cc,
            template_code=body.template_code,
            reference_no=ref,
            related_type=body.related_type or "purchase",
            related_id=body.related_id,
            vendor_id=vendor.id,
            expects_reply=body.template_code != "PURCHASE_ORDER",
            created_by=sender_name,
            created_by_email=sender_email,
            created_by_user_id=sender_user_id,
            row_id=row_id,
        )
        rows.append(row)
    return rows


@router.post("/email/compose", response_model=list[OutboxOut], status_code=201)
def compose(body: ComposeRequest, db: Session = Depends(get_db), current_user: User = Depends(require_write("vendors"))):
    rows = compose_vendor_emails(db, body, sender_name=current_user.full_name, sender_email=current_user.email, sender_user_id=current_user.id)
    db.commit()
    if body.send:
        rows = [mailer.send_now(db, row) for row in rows]
    return _outs(db, rows)


# --------------------------------------------------------------- outbox actions


def _outbox_row(db: Session, email_id: int) -> EmailOutbox:
    row = db.get(EmailOutbox, email_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Email not found")
    return row


def _may_act(user: User, row: EmailOutbox) -> None:
    if is_admin(user):
        return
    if row.kind == "ALERT":
        raise HTTPException(status_code=403, detail="Failure alerts can only be handled by an Admin.")
    module = "repairs" if row.related_type == "repair" else "vendors"
    if not can_write(user, module):
        raise HTTPException(status_code=403, detail="You do not have write access to this module.")


@router.get("/email/outbox", response_model=list[OutboxOut])
def outbox(
    status: str | None = Query(default=None),
    q: str | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=1000),
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    query = db.query(EmailOutbox)
    if status:
        query = query.filter(EmailOutbox.status == status.upper())
    if q and q.strip():
        like = f"%{q.strip()}%"
        query = query.filter(
            or_(EmailOutbox.subject.ilike(like), EmailOutbox.to_addrs.ilike(like), EmailOutbox.reference_no.ilike(like))
        )
    return _outs(db, query.order_by(EmailOutbox.created_at.desc(), EmailOutbox.id.desc()).limit(limit).all())


@router.post("/email/outbox/{email_id}/retry", response_model=OutboxOut)
def retry_email(email_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    row = _outbox_row(db, email_id)
    _may_act(current_user, row)
    return _outs(db, [mailer.retry(db, row, current_user.full_name)])[0]


@router.post("/email/outbox/{email_id}/cancel", response_model=OutboxOut)
def cancel_email(email_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    row = _outbox_row(db, email_id)
    _may_act(current_user, row)
    return _outs(db, [mailer.cancel(db, row, current_user.full_name)])[0]


@router.post("/email/outbox/{email_id}/replied", response_model=OutboxOut)
def vendor_replied(email_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    row = _outbox_row(db, email_id)
    _may_act(current_user, row)
    return _outs(db, [mailer.mark_replied(db, row, current_user.full_name)])[0]


# ------------------------------------------------------------ templates & smtp


@router.get("/email/templates")
def templates(db: Session = Depends(get_db), _: User = Depends(require_admin)):
    return mailer.list_templates(db)


@router.put("/email/templates/{code}")
def save_template(code: str, body: TemplateIn, db: Session = Depends(get_db), current_user: User = Depends(require_admin)):
    return mailer.save_template(db, code, subject=body.subject, body=body.body, active=body.active, updated_by=current_user.full_name)


@router.post("/email/templates/{code}/reset")
def reset_template(code: str, db: Session = Depends(get_db), current_user: User = Depends(require_admin)):
    return mailer.reset_template(db, code, current_user.full_name)


@router.get("/settings/smtp")
def read_smtp(db: Session = Depends(get_db), _: User = Depends(require_admin)):
    return mailer.smtp_settings(db)


@router.put("/settings/smtp")
def write_smtp(body: SmtpIn, db: Session = Depends(get_db), current_user: User = Depends(require_admin)):
    return mailer.save_smtp_settings(db, body.model_dump(), current_user.full_name)


@router.post("/settings/smtp/test")
def test_smtp(body: TestEmail, db: Session = Depends(get_db), current_user: User = Depends(require_admin)):
    config = mailer.smtp_config(db)
    try:
        send_message(
            config,
            to=[body.to],
            cc=None,
            subject="Asset Management System – test email",
            body=(
                f"This test email was sent by {current_user.full_name} from Settings > Email.\n\n"
                "If you can read it, vendor emails will be delivered."
            ),
        )
    except MailError as exc:
        return {"ok": False, "error": str(exc)}
    return {"ok": True, "error": None}
