"""Invoice PDF import (plan item 6) and the vendor Asset Information Requirement Form."""

from __future__ import annotations

import io
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user, require_read, require_write
from app.models.invoice import InvoiceImport
from app.models.user import User
from app.services import invoice_import as svc

router = APIRouter(prefix="/api/invoice-imports", tags=["invoices"])


class ItemOut(BaseModel):
    id: int
    line_no: int
    description: str | None = None
    asset_type_id: int | None = None
    brand: str | None = None
    model: str | None = None
    serial_number: str | None = None
    unit_price: Decimal | None = None
    tax_amount: Decimal | None = None
    warranty_months: int | None = None
    processor: str | None = None
    ram: str | None = None
    storage: str | None = None
    confidence: dict[str, Any] | None = None
    asset_id: int | None = None

    model_config = {"from_attributes": True}


class ImportOut(BaseModel):
    id: int
    reference_no: str | None = None
    file_id: int
    status: str
    vendor_id: int | None = None
    vendor_name: str | None = None
    vendor_gstin: str | None = None
    invoice_no: str | None = None
    invoice_date: date | None = None
    due_date: date | None = None
    po_number: str | None = None
    subtotal: Decimal | None = None
    cgst: Decimal | None = None
    sgst: Decimal | None = None
    igst: Decimal | None = None
    tax_total: Decimal | None = None
    grand_total: Decimal | None = None
    currency: str
    extraction_method: str
    extracted: dict[str, Any] | None = None
    confidence: dict[str, Any] | None = None
    issues: list[dict[str, Any]] = []
    uploaded_by: str | None = None
    reviewed_by: str | None = None
    approved_by: str | None = None
    approved_at: datetime | None = None
    rejected_reason: str | None = None
    error: str | None = None
    created_at: datetime
    updated_at: datetime
    items: list[ItemOut] = []
    can_approve: bool = False

    model_config = {"from_attributes": True}


class ItemIn(BaseModel):
    id: int | None = None
    description: str | None = Field(None, max_length=500)
    asset_type_id: int | None = None
    brand: str | None = Field(None, max_length=100)
    model: str | None = Field(None, max_length=100)
    serial_number: str | None = Field(None, max_length=100)
    unit_price: Decimal | None = Field(None, ge=0)
    tax_amount: Decimal | None = Field(None, ge=0)
    warranty_months: int | None = Field(None, ge=0, le=240)
    processor: str | None = Field(None, max_length=100)
    ram: str | None = Field(None, max_length=50)
    storage: str | None = Field(None, max_length=50)


class ReviewIn(BaseModel):
    vendor_id: int | None = None
    vendor_gstin: str | None = Field(None, max_length=20)
    invoice_no: str | None = Field(None, max_length=60)
    invoice_date: date | None = None
    due_date: date | None = None
    po_number: str | None = Field(None, max_length=60)
    currency: str | None = Field(None, pattern=r"^[A-Za-z]{3}$")
    subtotal: Decimal | None = Field(None, ge=0, max_digits=14, decimal_places=2)
    cgst: Decimal | None = Field(None, ge=0, max_digits=14, decimal_places=2)
    sgst: Decimal | None = Field(None, ge=0, max_digits=14, decimal_places=2)
    igst: Decimal | None = Field(None, ge=0, max_digits=14, decimal_places=2)
    tax_total: Decimal | None = Field(None, ge=0, max_digits=14, decimal_places=2)
    grand_total: Decimal | None = Field(None, ge=0, max_digits=14, decimal_places=2)
    items: list[ItemIn] | None = None


class RejectIn(BaseModel):
    reason: str = Field(min_length=3, max_length=1000)


def _out(row: InvoiceImport) -> ImportOut:
    out = ImportOut.model_validate(row)
    out.issues = row.issues or []
    out.can_approve = row.status in svc.EDITABLE and not svc.blocking(row.issues)
    return out


@router.get("", response_model=list[ImportOut])
def list_imports(db: Session = Depends(get_db), _: User = Depends(require_read("invoices"))):
    rows = db.query(InvoiceImport).order_by(InvoiceImport.created_at.desc()).limit(300).all()
    return [_out(r) for r in rows]


@router.post("", response_model=ImportOut, status_code=201)
def upload(
    file: UploadFile = File(...),
    asset_type_id: int | None = Form(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(require_write("invoices")),
):
    """asset_type_id (optional) is the type picked on Add asset, used for units the invoice does not classify."""
    return _out(svc.upload(db, file, by=user.full_name, by_email=user.email, default_type_id=asset_type_id))


@router.post("/autofill")
def autofill(
    file: UploadFile = File(...),
    asset_type_id: int | None = Form(default=None),
    fields: str | None = Form(default=None),
    db: Session = Depends(get_db),
    _: User = Depends(require_write("assets")),
):
    """Read a bill (PDF or photo) and return values for the Add asset form. Saves nothing.
    `fields` is the form's field list for the chosen type, so 'Label: value' lines are read."""
    from app.services.invoice_autofill import autofill as run

    return run(db, file, asset_type_id, fields)


class BillFormatField(BaseModel):
    key: str = Field(max_length=40)
    label: str = Field(max_length=80)
    group: str | None = Field(default=None, max_length=80)
    required: bool = False
    hint: str | None = Field(default=None, max_length=80)


class BillFormatIn(BaseModel):
    asset_type_id: int | None = None
    fields: list[BillFormatField] = Field(default_factory=list, max_length=60)


def _bill_format_response(db: Session, asset_type_id: int | None, fields: list[dict]) -> Response:
    from app.models.asset import AssetType
    from app.services.vendor_form import build_bill_format

    asset_type = db.get(AssetType, asset_type_id) if asset_type_id else None
    name = asset_type.name if asset_type else None
    data = build_bill_format(name, fields)
    return Response(
        content=data,
        media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="bill-format.pdf"'},
    )


@router.post("/requirement-form")
def bill_format(body: BillFormatIn, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    """The bill format to send to a vendor (PDF): the Add asset form for the chosen type, laid out
    as a bill. The page sends the form's own fields so the two always match."""
    return _bill_format_response(db, body.asset_type_id, [f.model_dump() for f in body.fields])


@router.get("/requirement-form")
def requirement_form(
    asset_type_id: int | None = None,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    """The same bill format with the common details only (no asset type form needed)."""
    return _bill_format_response(db, asset_type_id, [])


@router.get("/{import_id}", response_model=ImportOut)
def detail(import_id: int, db: Session = Depends(get_db), _: User = Depends(require_read("invoices"))):
    row = svc.load(db, import_id)
    if row.status in svc.EDITABLE:
        row.issues = svc.validate(db, row)
        db.commit()
        row = svc.load(db, import_id)
    return _out(row)


@router.get("/{import_id}/file")
def original(import_id: int, db: Session = Depends(get_db), _: User = Depends(require_read("invoices"))):
    stored = svc.pdf_bytes(db, svc.load(db, import_id))
    return Response(
        content=stored.file_data,
        media_type=stored.content_type,
        headers={"Content-Disposition": f'inline; filename="{stored.file_name}"', "X-Checksum-SHA256": stored.checksum_sha256},
    )


@router.put("/{import_id}", response_model=ImportOut)
def review(import_id: int, body: ReviewIn, db: Session = Depends(get_db), user: User = Depends(require_write("invoices"))):
    data = body.model_dump(exclude_unset=True)
    items = data.pop("items", None)
    return _out(svc.update(db, svc.load(db, import_id, lock=True), data, items, by=user.full_name))


@router.post("/{import_id}/approve", response_model=ImportOut)
def approve(import_id: int, db: Session = Depends(get_db), user: User = Depends(require_write("invoices"))):
    return _out(svc.approve(db, svc.load(db, import_id, lock=True), by=user.full_name))


@router.post("/{import_id}/reject", response_model=ImportOut)
def reject(import_id: int, body: RejectIn, db: Session = Depends(get_db), user: User = Depends(require_write("invoices"))):
    return _out(svc.reject(db, svc.load(db, import_id, lock=True), body.reason, by=user.full_name))
