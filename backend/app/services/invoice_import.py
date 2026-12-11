"""Invoice PDF to asset (plan item 6).

Upload -> text/OCR -> field mapping -> validation -> a person reviews and approves
-> assets are created, all in one transaction, one asset per serial number.
Nothing is created without that approval, and an approved import is never applied twice.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any

from fastapi import HTTPException, UploadFile
from sqlalchemy import func
from sqlalchemy.orm import Session, selectinload, undefer

from app.models.asset import Asset, AssetSpecification, AssetType
from app.models.files import StoredFile
from app.models.invoice import InvoiceImport, InvoiceImportItem
from app.models.vendor import Vendor
from app.services import file_store
from app.services.audit_trail import log_event
from app.services.codes import next_asset_code
from app.services.history import append_history
from app.services.invoice_asset_types import match_type
from app.services.invoice_extraction import OCR_POOR_SCAN, Extraction, extract
from app.services.references import reference_no
from app.services.warranty import apply_warranty

MAX_UNITS = 500
TOTAL_TOLERANCE = Decimal("1.00")
EDITABLE = {"READY_FOR_REVIEW", "NEEDS_MANUAL"}
HEADER_FIELDS = (
    "vendor_id",
    "vendor_name",
    "vendor_gstin",
    "invoice_no",
    "invoice_date",
    "due_date",
    "po_number",
    "currency",
    "subtotal",
    "cgst",
    "sgst",
    "igst",
    "tax_total",
    "grand_total",
)
# Names for messages; a field not listed here is shown with its key in plain words.
FIELD_LABELS = {
    "vendor_id": "Vendor",
    "vendor_name": "Vendor name",
    "vendor_gstin": "Vendor GSTIN",
    "invoice_no": "Invoice number",
    "invoice_date": "Invoice date",
    "due_date": "Due date",
    "po_number": "PO number",
    "currency": "Currency",
    "subtotal": "Taxable value",
    "cgst": "CGST",
    "sgst": "SGST",
    "igst": "IGST",
    "tax_total": "Tax total",
    "grand_total": "Invoice total",
}
# The review form shows the vendor's name and GSTIN in its Vendor row.
FORM_FIELD = {"vendor_name": "vendor_id", "vendor_gstin": "vendor_id"}
ITEM_FIELDS = ("description", "asset_type_id", "brand", "model", "serial_number", "unit_price", "tax_amount", "warranty_months", "processor", "ram", "storage")


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _bad(detail: str, code: int = 400) -> HTTPException:
    return HTTPException(status_code=code, detail=detail)


def load(db: Session, import_id: int, *, lock: bool = False) -> InvoiceImport:
    query = db.query(InvoiceImport).options(selectinload(InvoiceImport.items)).filter(InvoiceImport.id == import_id)
    if lock:
        query = query.with_for_update()
    row = query.first()
    if row is None:
        raise _bad("Invoice import not found", 404)
    return row


def _jsonable(value: Any) -> Any:
    if isinstance(value, (Decimal, date)):
        return str(value)
    return value


def _plain_name(value: str) -> str:
    """Lower-case letters and digits only, without company suffixes."""
    text = re.sub(r"\b(?:pvt|private|ltd|limited|llp|inc|m/s)\b\.?", " ", value.lower())
    return re.sub(r"[^a-z0-9]", "", text)


def _match_vendor(db: Session, gstin: str | None, name: str | None) -> Vendor | None:
    if gstin:
        vendor = db.query(Vendor).filter(func.upper(Vendor.gst_number) == gstin.upper()).first()
        if vendor:
            return vendor
    if name:
        wanted = _plain_name(name)
        if wanted:
            for vendor in db.query(Vendor).filter(Vendor.status == "Active").all():
                have = _plain_name(vendor.name)
                # Same name once punctuation, spaces and "Pvt Ltd" are ignored (OCR may drop spaces).
                if have and (have == wanted or (len(have) >= 6 and have in wanted)):
                    return vendor
    return None


def _build_items(db: Session, result: Extraction, default_type_id: int | None = None) -> list[InvoiceImportItem]:
    """One row per unit. Serial numbers are handed out to units in line order.

    default_type_id is the asset type chosen on Add asset; it fills only the units
    the invoice text does not classify. The reviewer can still change each unit.
    """
    serials = list(result.serials)
    items: list[InvoiceImportItem] = []
    lines = result.lines or []
    types = db.query(AssetType).filter(AssetType.is_active.is_(True)).all()
    for line in lines:
        kind = match_type(types, line.type_code)
        tax_each = None
        for _unit in range(max(1, min(line.quantity, MAX_UNITS - len(items)))):
            serial = serials.pop(0) if serials else None
            items.append(
                InvoiceImportItem(
                    line_no=len(items) + 1,
                    description=line.description,
                    asset_type_id=kind.id if kind else default_type_id,
                    brand=line.brand,
                    model=line.model,
                    serial_number=serial,
                    unit_price=line.unit_price,
                    tax_amount=tax_each,
                    warranty_months=line.warranty_months,
                    processor=line.processor,
                    ram=line.ram,
                    storage=line.storage,
                    confidence={
                        "brand": "low" if line.brand else None,
                        "model": "low" if line.model else None,
                        "serial_number": "high" if serial else None,
                        "unit_price": "high" if line.unit_price is not None else None,
                    },
                )
            )
    # Serial numbers with no line left for them still each need a row.
    for serial in serials[: MAX_UNITS - len(items)]:
        items.append(
            InvoiceImportItem(
                line_no=len(items) + 1, asset_type_id=default_type_id, serial_number=serial, confidence={"serial_number": "high"}
            )
        )
    return items


def upload(
    db: Session, file: UploadFile, *, by: str, by_email: str | None, default_type_id: int | None = None
) -> InvoiceImport:
    if default_type_id is not None:
        active = db.query(AssetType.id).filter(AssetType.id == default_type_id, AssetType.is_active.is_(True)).first()
        if active is None:
            raise _bad("The chosen asset type does not exist")
    stored = file_store.save_document(db, file, entity_type="invoice_import", entity_id=None, uploaded_by=by, uploaded_by_email=by_email)
    db.flush()
    data = file_store.load(db, stored.id).file_data
    duplicate_of = (
        db.query(InvoiceImport)
        .filter(InvoiceImport.file_checksum == stored.checksum_sha256, InvoiceImport.status != "REJECTED")
        .first()
    )
    result = extract(data)
    row = InvoiceImport(
        file_id=stored.id,
        file_checksum=stored.checksum_sha256,
        status="DUPLICATE" if duplicate_of else ("NEEDS_MANUAL" if result.error else "READY_FOR_REVIEW"),
        extraction_method=result.method,
        raw_text=result.text[:200000] or None,
        error=result.error or (f"Same file as {duplicate_of.reference_no}" if duplicate_of else None),
        uploaded_by=by,
        uploaded_by_email=by_email,
        extracted={
            "header": {k: _jsonable(v) for k, v in result.header.items()},
            "lines": [{k: _jsonable(v) for k, v in vars(line).items()} for line in result.lines],
            "serials": result.serials,
            # How sure the OCR engine was (scans only): the mean over the page and the score of each value read.
            "ocr": {"mean": result.ocr_mean, "scores": result.ocr_scores} if result.ocr_mean is not None else None,
        },
        confidence=result.confidence,
    )
    for key in (
        "vendor_name",
        "vendor_gstin",
        "invoice_no",
        "invoice_date",
        "due_date",
        "po_number",
        "currency",
        "subtotal",
        "cgst",
        "sgst",
        "igst",
        "tax_total",
        "grand_total",
    ):
        if key in result.header:
            setattr(row, key, result.header[key])
    vendor = _match_vendor(db, row.vendor_gstin, row.vendor_name)
    if vendor is not None:
        row.vendor_id = vendor.id
        row.vendor_name = vendor.name
        # A GSTIN that was read clearly and belongs to a registered vendor is not a guess; a match by name alone is.
        by_gstin = bool(row.vendor_gstin) and (vendor.gst_number or "").upper() == row.vendor_gstin.upper()
        trusted = by_gstin and (row.confidence or {}).get("vendor_gstin") == "high"
        row.confidence = {**(row.confidence or {}), "vendor_id": "high" if trusted else "low", "vendor_name": "high" if trusted else "low"}
    db.add(row)
    db.flush()
    row.reference_no = reference_no("invoice", row.id)
    stored.entity_id = row.id
    if not duplicate_of:
        row.items = _build_items(db, result, default_type_id)
    db.flush()
    row.issues = validate(db, row)
    log_event(
        db,
        "INVOICE_UPLOADED",
        entity_type="invoice",
        entity_id=row.id,
        scope=("invoice", row.id),
        summary=f"Invoice {row.invoice_no or '(number not read)'} uploaded as {row.reference_no}: {len(row.items)} unit(s) found by {row.extraction_method}",
        reference_no=row.reference_no,
        file_ids=[stored.id],
        performed_by=by,
        field_changes=[
            *_present_fields("invoice", row.id, row, HEADER_FIELDS),
            *_line_additions(row.items),
        ],
    )
    db.commit()
    return load(db, row.id)


# ------------------------------------------------------------------- validation


def validate(db: Session, row: InvoiceImport) -> list[dict[str, Any]]:
    """Problems that block approval ("error") and things to double-check ("warning")."""
    issues: list[dict[str, Any]] = []

    def add(level: str, field: str, message: str, line: int | None = None, fields: list[str] | None = None) -> None:
        # `fields` are all the values the message is about; the review form marks each of them "Check".
        issues.append({"level": level, "field": field, "fields": fields or [field], "line": line, "message": message})

    if row.status == "DUPLICATE":
        add("error", "file", "This exact file was uploaded before.")
    if row.vendor_id is None:
        add("error", "vendor_id", "Vendor is not in the vendor list. Choose the vendor or add it first.")
    if not row.invoice_no:
        add("error", "invoice_no", "Invoice number is missing.")
    if row.invoice_date is None:
        add("error", "invoice_date", "Invoice date is missing.")
    elif row.invoice_date > date.today():
        add("error", "invoice_date", "Invoice date is in the future.")
    if row.invoice_no and row.vendor_id:
        clash = (
            db.query(InvoiceImport)
            .filter(
                InvoiceImport.vendor_id == row.vendor_id,
                func.lower(InvoiceImport.invoice_no) == row.invoice_no.lower(),
                InvoiceImport.id != row.id,
                InvoiceImport.status.in_(("ASSETS_CREATED", "READY_FOR_REVIEW", "NEEDS_MANUAL")),
            )
            .first()
        )
        if clash:
            add("error", "invoice_no", f"Invoice {row.invoice_no} from this vendor is already imported as {clash.reference_no}.")
    if not row.items:
        add("error", "items", "No units found. Add a row for every unit on the invoice.")
    serials = [i.serial_number.strip().upper() for i in row.items if i.serial_number and i.serial_number.strip()]
    seen: set[str] = set()
    for item in row.items:
        n = item.line_no
        if not item.serial_number or not item.serial_number.strip():
            add("error", "serial_number", "Serial number is missing.", n)
        else:
            key = item.serial_number.strip().upper()
            if key in seen:
                add("error", "serial_number", f"Serial {key} appears twice on this invoice.", n)
            seen.add(key)
        if item.asset_type_id is None:
            add("error", "asset_type_id", "Choose the asset type.", n)
        if not (item.brand or "").strip() or not (item.model or "").strip():
            add("error", "brand", "Brand and model are required.", n)
        if item.unit_price is None:
            add("error", "unit_price", "Unit price is missing.", n)
        if item.warranty_months is None:
            add("warning", "warranty_months", "Warranty period not found.", n)
    if serials:
        existing = {
            s.upper()
            for (s,) in db.query(Asset.serial_number).filter(func.upper(Asset.serial_number).in_(serials)).all()
        }
        for item in row.items:
            if item.serial_number and item.serial_number.strip().upper() in existing and item.asset_id is None:
                add("error", "serial_number", f"Serial {item.serial_number} already belongs to an asset.", item.line_no)
    lines = (row.extracted or {}).get("lines") or []
    expected_units = sum(int(line.get("quantity") or 0) for line in lines)
    if expected_units and expected_units != len(row.items):
        add("warning", "items", f"The invoice lists {expected_units} unit(s) but there are {len(row.items)} row(s).")
    total_checked = _arithmetic(row, add)
    stated = (row.extracted or {}).get("header") or {}
    discounted = bool(_dec(stated.get("discount"))) or any(line.get("discount_pct") for line in lines)
    if (
        not total_checked
        and not discounted  # the unit price is the rate before a discount, so it cannot be added up
        and row.grand_total is not None
        and row.items
        and all(i.unit_price is not None for i in row.items)
    ):
        units = sum((i.unit_price or Decimal("0")) + (i.tax_amount or Decimal("0")) for i in row.items)
        tax = row.tax_total or Decimal("0") if not any(i.tax_amount for i in row.items) else Decimal("0")
        if abs(units + tax - row.grand_total) > TOTAL_TOLERANCE:
            add("warning", "grand_total", f"Units plus tax come to {units + tax:,.2f}, the invoice total is {row.grand_total:,.2f}.")
    ocr = (row.extracted or {}).get("ocr") or {}
    if ocr.get("mean") is not None and ocr["mean"] < OCR_POOR_SCAN:
        add(
            "warning",
            "file",
            f"This scan is of poor quality (the reader was {ocr['mean']:.0%} sure on average). Check every value against the PDF.",
        )
    if row.extraction_method != "none" and "currency" not in (row.confidence or {}):
        add("warning", "currency", f"The invoice does not say which currency it is in; {row.currency} is assumed.")
    scanned = row.extraction_method.startswith("ocr")
    for key, level in (row.confidence or {}).items():
        if level == "low" and key in HEADER_FIELDS:
            label = FIELD_LABELS.get(key, key.replace("_", " ").capitalize())
            how = "was read unclearly from the scan" if scanned else "was guessed"
            add("warning", key, f"{label} {how}; check it.", fields=[FORM_FIELD.get(key, key)])
    return issues


def _dec(value: Any) -> Decimal | None:
    if value in (None, ""):
        return None
    try:
        return Decimal(str(value))
    except InvalidOperation:
        return None


def _m(value: Decimal) -> str:
    return f"{value:,.2f}"


def _arithmetic(row: InvoiceImport, add: Any) -> bool:
    """The invoice's own numbers must agree with each other (quantity x rate, lines vs taxable value, tax lines vs
    tax total, taxable value + tax vs invoice total). Nothing is corrected here: a disagreement is reported with the
    values it is about, because the PDF may be wrong or the reader may have misread a digit, and a person decides.
    Returns True when the invoice total was compared with the taxable value and tax."""
    extracted = row.extracted or {}
    stated = extracted.get("header") or {}
    lines = extracted.get("lines") or []
    tol = TOTAL_TOLERANCE
    taxable, grand = row.subtotal, row.grand_total
    parts = {key: getattr(row, key) for key in ("cgst", "sgst", "igst") if getattr(row, key) is not None}
    rates = {key: _dec(stated.get(f"{key}_rate")) for key in parts}
    parts_sum = sum(parts.values(), Decimal("0"))
    tax = row.tax_total if row.tax_total is not None else (parts_sum if parts else None)

    if parts and row.tax_total is not None and abs(parts_sum - row.tax_total) > tol:
        add(
            "warning",
            "tax_total",
            f"{' + '.join(k.upper() for k in parts)} add up to {_m(parts_sum)}, but the tax total is {_m(row.tax_total)}.",
            fields=["tax_total", *parts],
        )
    if parts.get("igst") and (parts.get("cgst") or parts.get("sgst")):
        add("warning", "igst", "The invoice has IGST and CGST/SGST together; only one kind of tax applies to a sale.", fields=["igst", "cgst", "sgst"])
    if parts.get("cgst") is not None and parts.get("sgst") is not None and abs(parts["cgst"] - parts["sgst"]) > Decimal("0.01"):
        add("warning", "cgst", f"CGST ({_m(parts['cgst'])}) and SGST ({_m(parts['sgst'])}) should be equal.", fields=["cgst", "sgst"])
    if taxable is not None:
        for key, amount in parts.items():
            rate = rates.get(key)
            if rate and abs(taxable * rate / 100 - amount) > tol:
                add(
                    "warning",
                    key,
                    f"{key.upper()} at {rate.normalize():f}% of {_m(taxable)} is {_m(taxable * rate / 100)}, the invoice shows {_m(amount)}.",
                    fields=[key, "subtotal"],
                )

    # The taxable value: as printed, or, when it was not read, what the tax lines imply (used to compare, never stored).
    base, implied = taxable, False
    if base is None and parts_sum:
        rate_sum = sum((rates[k] or Decimal("0")) for k in parts)
        if rate_sum:
            base, implied = parts_sum * 100 / rate_sum, True
    compared = False
    if grand is not None and base is not None:
        expected = base + (tax or Decimal("0"))
        round_off = _dec(stated.get("round_off")) or Decimal("0")
        if min(abs(expected + round_off - grand), abs(expected - grand)) > tol:
            what = "The taxable value implied by the tax" if implied else "Taxable value"
            add(
                "warning",
                "grand_total",
                f"{what} ({_m(base)}) plus tax ({_m(tax or Decimal('0'))}) comes to {_m(expected)}, but the invoice total is {_m(grand)}.",
                fields=["grand_total", "tax_total"] if implied else ["grand_total", "subtotal", "tax_total"],
            )
        compared = True

    line_total, counted = Decimal("0"), 0
    for n, line in enumerate(lines, start=1):
        qty, rate, amount = line.get("quantity"), _dec(line.get("unit_price")), _dec(line.get("amount"))
        if amount is not None:
            line_total += amount
            counted += 1
        if qty and rate is not None and amount is not None:
            pct = _dec(line.get("discount_pct")) or Decimal("0")
            wanted = rate * int(qty) * (100 - pct) / 100
            if abs(wanted - amount) > tol:
                add("warning", "items", f"Item {n}: {int(qty)} x {_m(rate)} is {_m(wanted)}, but the invoice shows {_m(amount)}.", fields=["items"])
    if lines and counted == len(lines) and base is not None:
        discount = _dec(stated.get("discount")) or Decimal("0")
        net = line_total - (0 if any(line.get("discount_pct") for line in lines) else discount)
        gap = base - net
        what = "taxable value implied by the tax" if implied else "taxable value"
        if gap > tol:
            # Usually a service or freight line that is not an asset; it may also be an item that was not read.
            add(
                "warning",
                "items",
                f"The items found add up to {_m(net)}, which is {_m(gap)} less than the {what} ({_m(base)}). "
                "The rest may be a service or freight line, or an item that could not be read.",
                fields=["items"],
            )
        elif gap < -tol:
            add(
                "warning",
                "subtotal",
                f"The items add up to {_m(net)}, which is {_m(-gap)} more than the {what} ({_m(base)}).",
                fields=["subtotal", "items"],
            )
    return compared


def blocking(issues: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    return [i for i in issues or [] if i["level"] == "error"]


# ----------------------------------------------------------------------- review


def _field_change(entity: str, entity_id: int | None, field: str, old: Any, new: Any) -> dict[str, Any] | None:
    old_value, new_value = _jsonable(old), _jsonable(new)
    if old_value == new_value:
        return None
    return {"entity": entity, "id": entity_id, "field": field, "old": old_value, "new": new_value}


def _present_fields(entity: str, entity_id: int | None, row: Any, fields: tuple[str, ...]) -> list[dict[str, Any]]:
    changes = []
    for key in fields:
        value = _jsonable(getattr(row, key))
        if value not in (None, ""):
            changes.append({"entity": entity, "id": entity_id, "field": key, "old": None, "new": value})
    return changes


def _line_additions(items: list[InvoiceImportItem]) -> list[dict[str, Any]]:
    """One stored invoice row is one unit. Optional blanks are left out, not recorded as empty values."""
    changes: list[dict[str, Any]] = []
    for item in items:
        label = f"line {item.line_no}"
        changes.extend(_present_fields(label, item.id, item, ITEM_FIELDS))
        changes.append({"entity": label, "id": item.id, "field": "quantity", "old": None, "new": 1})
        if item.unit_price is not None:
            total = item.unit_price + (item.tax_amount or Decimal("0"))
            changes.append({"entity": label, "id": item.id, "field": "line_total", "old": None, "new": _jsonable(total)})
    return changes


def update(db: Session, row: InvoiceImport, header: dict[str, Any], items: list[dict[str, Any]] | None, *, by: str) -> InvoiceImport:
    if row.status not in EDITABLE:
        raise _bad("Only an invoice waiting for review can be changed")
    before_header = {key: _jsonable(getattr(row, key)) for key in HEADER_FIELDS}
    before_items = {
        item.id: {key: _jsonable(getattr(item, key)) for key in ITEM_FIELDS} for item in list(row.items)
    }
    if "vendor_id" in header and header["vendor_id"] is not None:
        vendor = db.get(Vendor, header["vendor_id"])
        if vendor is None:
            raise _bad("Vendor not found", 404)
        header["vendor_name"] = vendor.name
    corrected: dict[str, str] = {}
    for key in HEADER_FIELDS:
        if key in header:
            value = header[key]
            if key == "currency":
                if not value:
                    continue  # the column cannot be empty
                value = str(value).upper()
            if getattr(row, key) != value:
                corrected[key] = "entered"
            setattr(row, key, value)
    if corrected:
        # Changed by the reviewer: no longer "guessed", so the Check flag goes. The original is kept in `extracted`.
        row.confidence = {**(row.confidence or {}), **corrected}
    if items is not None:
        if len(items) > MAX_UNITS:
            raise _bad(f"At most {MAX_UNITS} units per invoice")
        current = {i.id: i for i in row.items}
        keep: list[InvoiceImportItem] = []
        for index, data in enumerate(items, start=1):
            item = current.get(data.get("id")) if data.get("id") else None
            if item is None:
                item = InvoiceImportItem(import_id=row.id)
            for key in ITEM_FIELDS:
                if key in data:
                    value = data[key]
                    setattr(item, key, value.strip() if isinstance(value, str) else value)
            item.line_no = index
            keep.append(item)
        row.items = keep
    row.reviewed_by = by
    db.flush()
    row.issues = validate(db, row)
    changes: list[dict[str, Any]] = []
    for key in HEADER_FIELDS:
        change = _field_change("invoice", row.id, key, before_header[key], getattr(row, key))
        if change is not None:
            changes.append(change)
    kept = {item.id for item in row.items}
    for item in row.items:
        previous = before_items.get(item.id)
        label = f"line {item.line_no}"
        if previous is None:
            changes.extend(_line_additions([item]))
            continue
        for key in ITEM_FIELDS:
            change = _field_change(label, item.id, key, previous[key], getattr(item, key))
            if change is not None:
                changes.append(change)
    for old_id, previous in before_items.items():
        if old_id in kept:
            continue
        for key, value in previous.items():
            if value not in (None, ""):
                changes.append({"entity": "removed line", "id": old_id, "field": key, "old": value, "new": None})
    log_event(
        db,
        "INVOICE_REVIEWED",
        entity_type="invoice",
        entity_id=row.id,
        scope=("invoice", row.id),
        summary=f"{row.reference_no} corrected by {by}",
        reference_no=row.reference_no,
        performed_by=by,
        field_changes=changes or None,
    )
    db.commit()
    return load(db, row.id)


def reject(db: Session, row: InvoiceImport, reason: str | None, *, by: str) -> InvoiceImport:
    reason = (reason or "").strip()
    if not reason:
        raise _bad("Give a reason for rejecting")
    if row.status == "ASSETS_CREATED":
        raise _bad("Assets were already created from this invoice")
    row.status = "REJECTED"
    row.rejected_reason = reason
    log_event(db, "INVOICE_REJECTED", entity_type="invoice", entity_id=row.id, scope=("invoice", row.id), summary=f"{row.reference_no} rejected", reason=reason, reference_no=row.reference_no, performed_by=by)
    db.commit()
    return load(db, row.id)


def approve(db: Session, row: InvoiceImport, *, by: str) -> InvoiceImport:
    """Create one asset per unit, all or none. Each asset's history names the invoice."""
    if row.status == "ASSETS_CREATED":
        raise _bad("Assets were already created from this invoice")
    if row.status not in EDITABLE:
        raise _bad("This invoice cannot be approved")
    row.issues = validate(db, row)
    errors = blocking(row.issues)
    if errors:
        db.commit()
        raise _bad(f"Fix {len(errors)} problem(s) before approving: " + "; ".join(e["message"] for e in errors[:5]))
    extracted_lines = (row.extracted or {}).get("lines") or []
    created: list[str] = []
    for item in row.items:
        asset_type = db.get(AssetType, item.asset_type_id)
        asset = Asset(
            asset_code=next_asset_code(db, asset_type),
            asset_type_id=asset_type.id,
            vendor_id=row.vendor_id,
            brand=item.brand.strip(),
            model=item.model.strip(),
            serial_number=item.serial_number.strip(),
            purchase_date=row.invoice_date,
            received_date=row.invoice_date,
            purchase_cost=(item.unit_price or Decimal("0")) + (item.tax_amount or Decimal("0")),
            warranty_months=item.warranty_months,
            status="AVAILABLE",
            condition="New",
            notes=f"Registered from invoice {row.invoice_no} ({row.reference_no})",
        )
        apply_warranty(asset)
        db.add(asset)
        db.flush()
        if item.processor or item.ram or item.storage:
            db.add(AssetSpecification(asset_id=asset.id, processor=item.processor, ram=item.ram, storage=item.storage))
        item.asset_id = asset.id
        append_history(
            db,
            asset_id=asset.id,
            action="ADDED_TO_INVENTORY",
            description=f"Added from invoice {row.invoice_no} ({row.reference_no}), approved by {by}",
            performed_by=by,
            event_date=row.invoice_date,
            metadata={
                "invoice_import": row.reference_no,
                "invoice_no": row.invoice_no,
                # The invoice line this unit was read from (None for a unit the reviewer added).
                "extracted": next((ln for ln in extracted_lines if ln.get("description") == item.description), None),
                "approved_values": {k: _jsonable(getattr(item, k)) for k in ITEM_FIELDS},
            },
        )
        created.append(asset.asset_code)
    row.status = "ASSETS_CREATED"
    row.approved_by = by
    row.approved_at = now_utc()
    log_event(
        db,
        "INVOICE_APPROVED",
        entity_type="invoice",
        entity_id=row.id,
        scope=("invoice", row.id),
        summary=f"{row.reference_no} approved by {by}: {len(created)} asset(s) created",
        reference_no=row.reference_no,
        performed_by=by,
        details={"assets": created, "extracted_header": (row.extracted or {}).get("header"), "approved_header": {k: _jsonable(getattr(row, k)) for k in HEADER_FIELDS}},
    )
    db.commit()
    return load(db, row.id)


def source_invoice(db: Session, asset_id: int) -> dict | None:
    """The invoice an asset was registered from, for the asset page. None for assets added by hand.

    Only an import whose assets were created counts. The PDF itself is served by
    GET /api/invoice-imports/{id}/file, which keeps the Invoices permission.
    """
    row = (
        db.query(InvoiceImport)
        .join(InvoiceImportItem, InvoiceImportItem.import_id == InvoiceImport.id)
        .filter(InvoiceImportItem.asset_id == asset_id, InvoiceImport.status == "ASSETS_CREATED")
        .order_by(InvoiceImport.id.desc())
        .first()
    )
    if row is None:
        return None
    return {
        "import_id": row.id,
        "reference_no": row.reference_no,
        "invoice_no": row.invoice_no,
        "invoice_date": row.invoice_date,
        "vendor_name": row.vendor_name,
    }


def pdf_bytes(db: Session, row: InvoiceImport) -> StoredFile:
    return db.query(StoredFile).options(undefer(StoredFile.file_data)).filter(StoredFile.id == row.file_id).one()
