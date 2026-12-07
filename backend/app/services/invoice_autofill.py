"""Fill the Add asset form from a bill (PDF or photo of a bill).

Reads the bill with the text layer or OCR and returns the values the asset form asks
for. Nothing is saved: the person checks the values, completes the rest of the form
and registers the asset. The bill itself is attached to the asset by the form.
"""

from __future__ import annotations

import io
import re
import json
from decimal import Decimal
from typing import Any

from fastapi import HTTPException, UploadFile
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.asset import AssetType
from app.services.invoice_asset_types import kind_is_type
from app.services.invoice_extraction import (
    TYPE_KEYWORDS,
    ExtractedLine,
    Extraction,
    extract,
    parse_date,
    ocr_image_file,
    respace_ocr,
    rule_based,
)
from app.services.invoice_import import _match_vendor
from app.services.invoice_lines import money as parse_money
from app.services.invoice_lines import read_labelled


def _bad(detail: str) -> HTTPException:
    return HTTPException(status_code=400, detail=detail)


def _read(upload: UploadFile) -> bytes:
    limit = get_settings().max_upload_bytes
    data = upload.file.read(limit + 1)
    if not data:
        raise _bad("The file is empty")
    if len(data) > limit:
        raise _bad(f"The file is larger than {limit // (1024 * 1024)} MB")
    return data


def read_bill(data: bytes) -> Extraction:
    """Text from a PDF (its text layer, else OCR) or from an image (OCR)."""
    if data.startswith(b"%PDF-"):
        return extract(data)
    try:
        from PIL import Image

        with Image.open(io.BytesIO(data)) as probe:
            probe.verify()
    except Exception as exc:  # noqa: BLE001
        raise _bad("Upload the bill as a PDF or an image (JPG, PNG, WEBP).") from exc
    text = ocr_image_file(data)
    if not text or len(text.strip()) < 20:
        return Extraction(text="", method="none", error="No text could be read from this image. Enter the details by hand.")
    result = rule_based(respace_ocr(text))
    result.method = "ocr"
    return result


def _processor(raw: str | None) -> tuple[str | None, str | None]:
    """('Intel Core i5', '13th Gen') from 'Core i5-1335U'."""
    if not raw:
        return None, None
    text = raw.strip()
    match = re.search(r"i([3579])[\-\s]?(\d{4,5})?", text, re.I)
    if match:
        generation = None
        digits = match.group(2)
        if digits:
            # 5-digit models (12700H) and 4-digit models from the 10th generation (1235U) start
            # with the generation; older 4-digit ones (8250U) have a single digit.
            lead = digits[:2] if len(digits) == 5 or int(digits[:2]) >= 10 else digits[:1]
            generation = f"{int(lead)}th Gen"
        return f"Intel Core i{match.group(1)}", generation
    ryzen = re.search(r"ryzen\s*(\d)", text, re.I)
    if ryzen:
        return f"AMD Ryzen {ryzen.group(1)}", None
    apple = re.search(r"\bM([1-4])\b", text)
    if apple:
        return f"Apple M{apple.group(1)}", None
    return text[:100], None


def _storage(raw: str | None) -> tuple[str | None, str | None]:
    if not raw:
        return None, None
    match = re.search(r"(\d{1,4})\s*(GB|TB)\s*(SSD|HDD|NVMe)?", raw, re.I)
    if not match:
        return raw, None
    size = f"{match.group(1)} {match.group(2).upper()}"
    kind = match.group(3)
    if kind:
        kind = "NVMe" if kind.lower() == "nvme" else kind.upper()
    return size, kind


def _unit_count(result: Extraction) -> int:
    return max(sum(line.quantity for line in result.lines), len(result.serials), 0)


def _choose_line(lines: list[ExtractedLine], asset_type: AssetType | None) -> ExtractedLine | None:
    if not lines:
        return None
    if asset_type is not None:
        for line in lines:
            if kind_is_type(line.type_code, asset_type):
                return line
    return lines[0]


def _label(line: ExtractedLine) -> str:
    return " ".join(part for part in (line.brand, line.model) if part) or (line.description or "")[:40]


def _line_note(lines: list[ExtractedLine], line: ExtractedLine, asset_type: AssetType | None) -> str | None:
    """Why the item that was filled in may not be the one the person means; None when it clearly is.

    A line of another kind is reported separately ("reads as a Laptop, but ..."). This covers the two cases where
    the choice is a guess: several lines of the chosen kind, and no line the reader could recognise at all.
    """
    if asset_type is None:
        return None
    matches = [candidate for candidate in lines if kind_is_type(candidate.type_code, asset_type)]
    if len(matches) > 1:
        return (
            f"The bill lists {len(matches)} {asset_type.name} lines; the first ({_label(line)}) was filled in. "
            "Check it is the right one."
        )
    if not matches and not line.type_code:
        recognised = any(kind_is_type(kind, asset_type) for kind, _ in TYPE_KEYWORDS)
        if recognised or len(lines) > 1:
            return (
                f"No line on this bill matches the selected asset type ({asset_type.name}); the first item "
                f"({_label(line)}) was filled in. Check it is the right one."
            )
    return None


def _serial_for(line: ExtractedLine | None, lines: list[ExtractedLine], serials: list[str]) -> str | None:
    """The serial number of the item that was filled in, never one printed under another item.

    The serials printed under the item come first. When the layout lists them apart from the items (so no item has
    its own), the bill's first serial belongs to the first item only.
    """
    if line is None:
        return serials[0] if serials else None
    if line.serials:
        return line.serials[0]
    if not any(candidate.serials for candidate in lines) and serials and (len(lines) <= 1 or line is lines[0]):
        return serials[0]
    return None


MAIN_KEYS = {"brand", "model", "serial_number", "purchase_cost", "purchase_date", "warranty_months"}


def _form_fields(raw: str | None) -> list[dict]:
    """The labels of the Add asset form for the chosen type, sent by the page."""
    try:
        data = json.loads(raw) if raw else []
    except ValueError:
        return []
    out = []
    for item in data[:80] if isinstance(data, list) else []:
        key, label = str(item.get("key") or "")[:40], str(item.get("label") or "")[:80]
        if key and label:
            out.append({"key": key, "label": label})
    return out


def _months(value: str) -> int | None:
    match = re.search(r"(\d{1,3})\s*(years?|yrs?|y|months?|mos?|m)?", value, re.I)
    if not match:
        return None
    number, unit = int(match.group(1)), (match.group(2) or "").lower()
    if unit.startswith("y"):
        return number * 12
    if unit.startswith("m"):
        return number
    return number * 12 if number <= 10 else number


def _apply_labelled(out: dict[str, Any], text: str, form_fields: list[dict]) -> None:
    """Values written as 'Label: value' (the bill format) win over what was guessed."""
    if not form_fields:
        return
    found = read_labelled(text, [f["label"] for f in form_fields])
    fields, conf, specs = out["fields"], out["confidence"], out["specs"]
    for item in form_fields:
        value = found.get(item["label"])
        key = item["key"]
        if not value:
            continue
        if key == "purchase_cost":
            number = re.search(r"\d[\d,]*(?:\.\d{1,2})?", value)
            amount = parse_money(number.group(0)) if number else None
            if amount is not None:
                fields[key], conf[key] = str(amount), "high"
        elif key == "purchase_date":
            day = parse_date(value)
            if day:
                fields[key], conf[key] = day.isoformat(), "high"
        elif key == "warranty_months":
            months = _months(value)
            if months:
                fields[key], conf[key] = months, "high"
        elif key == "serial_number":
            serials = [s for s in re.split(r"[,;\s]+", value.upper()) if s]
            if serials:
                fields[key], conf[key] = serials[0], "high"
                out["unit_count"] = max(out["unit_count"], len(serials))
        elif key in MAIN_KEYS:
            fields[key], conf[key] = value[:100], "high"
        else:
            specs[key] = value[:100]


def autofill(db: Session, upload: UploadFile, asset_type_id: int | None, fields_json: str | None = None) -> dict[str, Any]:
    asset_type = None
    if asset_type_id is not None:
        asset_type = db.query(AssetType).filter(AssetType.id == asset_type_id, AssetType.is_active.is_(True)).first()
        if asset_type is None:
            raise _bad("The chosen asset type does not exist")
    result = read_bill(_read(upload))
    out: dict[str, Any] = {
        "method": result.method,
        "error": result.error,
        "fields": {},
        "specs": {},
        "confidence": {},
        "notes": [],
        "unit_count": 0,
        "invoice_no": result.header.get("invoice_no"),
        "vendor_name": result.header.get("vendor_name"),
    }
    if result.error:
        return out

    line = _choose_line(result.lines, asset_type)
    fields: dict[str, Any] = out["fields"]
    conf: dict[str, str] = out["confidence"]

    def put(key: str, value: Any, level: str = "low") -> None:
        if value not in (None, ""):
            fields[key] = value.isoformat() if hasattr(value, "isoformat") else value
            conf[key] = level

    header = result.header
    vendor = _match_vendor(db, header.get("vendor_gstin"), header.get("vendor_name"))
    if vendor is not None:
        put("vendor_id", vendor.id, "high")
        out["vendor_name"] = vendor.name
    put("purchase_date", header.get("invoice_date"), result.confidence.get("invoice_date", "low"))
    count = _unit_count(result)
    out["unit_count"] = count

    if line is not None:
        put("brand", line.brand)
        put("model", line.model)
        unit_price = line.unit_price
        if unit_price is None and line.amount is not None and line.quantity:
            unit_price = (line.amount / line.quantity).quantize(Decimal("0.01"))
        put("purchase_cost", str(unit_price) if unit_price is not None else None, "high")
        put("warranty_months", line.warranty_months)
        processor, generation = _processor(line.processor)
        size, kind = _storage(line.storage)
        specs = {
            "processor": processor,
            "generation": generation,
            "ram": line.ram,
            "storage": size,
            "storage_type": kind,
        }
        out["specs"] = {k: v for k, v in specs.items() if v}
        if asset_type and line.type_code and not kind_is_type(line.type_code, asset_type):
            out["notes"].append(
                f"The bill reads as a {line.type_code.title()}, but {asset_type.name} is selected. Check the asset type."
            )
        guess = _line_note(result.lines, line, asset_type)
        if guess:
            out["notes"].append(guess)
    elif header.get("grand_total") is not None and count <= 1:
        put("purchase_cost", str(header["grand_total"]), "low")

    serial = _serial_for(line, result.lines, result.serials)
    if serial:
        put("serial_number", serial, "high")
    elif result.serials and line is not None:
        out["notes"].append("The serial numbers on this bill are printed under other items, so none was filled in for this one.")
    if count > 1:
        others = f" Serial numbers on the bill: {', '.join(result.serials)}." if len(result.serials) > 1 else ""
        out["notes"].append(
            f"This bill lists {count} units. The first one is filled in; upload the bill again for each of the others."
            + others
        )
    _apply_labelled(out, result.text, _form_fields(fields_json))
    if not fields and not out["specs"]:
        out["notes"].append("Nothing could be matched on this bill. Enter the details by hand.")
    return out
