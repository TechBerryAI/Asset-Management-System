"""Reading a vendor invoice PDF into fields (plan item 6). Provider-independent.

Text:   pypdf reads digital PDFs. Scanned PDFs need OCR; OCR runs only when
        pytesseract + pdf2image and the Tesseract program are installed (they are
        not by default), otherwise the invoice is marked for manual entry.
Fields: the built-in rule-based reader (labels such as "Invoice No", GSTIN,
        "Serial No") runs by default and never sends data anywhere.
        INVOICE_AI_PROVIDER=local_http sends the invoice text to INVOICE_AI_URL
        (an approved internal model server) and expects the JSON described in
        docs/INVOICE_IMPORT_GUIDE.md. No cloud AI provider is built in: choosing
        one is a management and IT-security decision.
Every field carries a confidence: "high" (found next to its label), "low"
(guessed) or missing.
"""

from __future__ import annotations

import io
import json
import logging
import os
import re
import unicodedata
import urllib.request
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from app.services.invoice_lines import item_blocks, read_figures, read_serials, read_vendor

logger = logging.getLogger(__name__)

BRANDS = (
    "Dell", "HP", "Hewlett Packard", "Lenovo", "Apple", "Asus", "Acer", "Samsung", "LG", "Logitech", "Microsoft",
    "Cisco", "Epson", "Canon", "BenQ", "ViewSonic", "Intel", "AMD", "Zebronics", "Seagate", "WD",
    "Western Digital", "Kingston", "SanDisk", "Toshiba", "Huawei", "OnePlus", "Xiaomi", "TP-Link", "MSI",
    "Razer", "Jabra", "Poly", "Plantronics", "Brother", "Ricoh", "Xerox", "Kyocera", "Honeywell", "Zebra",
    "Dahua", "Hikvision", "CP Plus", "D-Link", "Netgear", "Ubiquiti", "MikroTik", "Juniper", "Fortinet",
    "APC", "Luminous", "Microtek", "Realme", "Oppo", "Vivo", "Sony", "Panasonic", "Philips", "Crucial",
    "Corsair", "Gigabyte", "Transcend", "Targus", "Amazon", "Redmi", "Google", "Nokia", "Motorola",
    "Aruba", "Ruckus", "Sophos", "Palo Alto", "Check Point", "Eaton", "Numeric", "Frontech", "iBall",
)
TYPE_KEYWORDS = (
    ("LAPTOP", ("laptop", "notebook", "latitude", "thinkpad", "elitebook", "probook", "macbook", "vostro", "inspiron", "ideapad", "zenbook", "vivobook")),
    ("DESKTOP", ("desktop", "workstation", "optiplex", "thinkcentre", "tower pc", "all-in-one", "mini pc")),
    ("MONITOR", ("monitor", "display")),
    ("MOUSE", ("mouse",)),
    ("KEYBOARD", ("keyboard",)),
)
# Products that have no asset-type code here but still start an item on a bill.
PRODUCT_WORDS = (
    "printer", "scanner", "router", "switch", "ups", "tablet", "mobile", "smartphone", "phone", "projector",
    "camera", "cctv", "server", "headset", "headphone", "webcam", "adapter", "charger", "hard disk", "ssd",
    "pen drive", "access point", "firewall", "docking", "speaker", "tv", "television", "television",
)
_MONEY = r"(?:Rs\.?|INR|₹)?\s*([\d,]+(?:\.\d{1,2})?)"
_GSTIN = re.compile(r"\b(\d{2}[A-Z]{5}\d{4}[A-Z][A-Z\d]Z[A-Z\d])\b")
_INVOICE_NO = re.compile(r"(?:Tax\s*)?(?:Invoice|Bill|Inv)\s*(?:No\.?|Number|#)\s*[:\-.]?\s*([A-Z0-9][A-Z0-9/\-]{2,40})", re.I)
_PO_NO = re.compile(r"\bP\.?\s?O\.?\s*(?:No\.?|Number|#)\s*[:\-]?\s*([A-Z0-9][A-Z0-9/\-]{2,40})", re.I)
_DATE_VALUE = (
    r"(\d{1,2}[/\-.]\d{1,2}[/\-.]\d{2,4}|\d{4}-\d{2}-\d{2}|\d{1,2}[\s\-]*[A-Za-z]{3,9}[\s\-,]*\d{4})"
)
# The invoice date is looked for under its own labels first; a bare "Date" comes last.
_DATE_LABELS = tuple(
    re.compile(label + r"\s*[:\-]?\s*" + _DATE_VALUE, re.I)
    for label in (r"(?:Tax\s*)?Invoice\s*Date", r"Date\s*of\s*Invoice", r"Bill\s*Date", r"Dated?(?!\s*of\s*(?:supply|order))")
)
_GRAND = re.compile(r"(?:Grand\s*Total|Total\s*Amount|Invoice\s*Total|Amount\s*Payable|Total\s*Payable)\s*[:\-]?\s*" + _MONEY, re.I)
_SUBTOTAL = re.compile(r"(?:Sub\s*-?\s*Total|Taxable\s*(?:Value|Amount))\s*[:\-]?\s*" + _MONEY, re.I)
_TAX_TOTAL = re.compile(r"(?:Total\s*(?:Tax|GST)|Tax\s*Amount)\s*[:\-]?\s*" + _MONEY, re.I)
_TAX_PART = re.compile(r"\b(?:IGST|CGST|SGST)\b[^\n\d%]*(?:\d{1,2}(?:\.\d+)?\s*%)?[^\n\d]*" + _MONEY, re.I)
_SERIAL = re.compile(r"\b(?:S/?N\b|Serial\s*(?:No\.?|Number|Nos\.?)?|Service\s*Tag)\s*[:#\-]?\s*([A-Z0-9][A-Z0-9\-]{4,30})", re.I)
_SERIAL_LIST = re.compile(r"Serial\s*(?:Numbers?|Nos\.?)\s*[:\-]\s*([A-Z0-9][A-Z0-9,; \t\-]{4,2000})", re.I)
_WARRANTY = re.compile(r"(\d{1,2})\s*(?:-|\s)?\s*(years?|yrs?|months?)\s*(?:on-?site\s*|comprehensive\s*)?warranty|warranty\s*[:\-]?\s*(\d{1,2})\s*(years?|yrs?|months?)", re.I)
_LINE = re.compile(
    r"^\s*(?:\d{1,3}[.)]?\s+)?(?P<desc>[A-Za-z].{4,200}?)\s+(?P<qty>\d{1,5})\s*(?:Nos?\.?|Pcs|Units?|EA)?\s+"
    r"(?P<rate>[\d,]+\.\d{2})\s+(?P<amount>[\d,]+\.\d{2})\s*$",
    re.M,
)
_CPU = re.compile(r"\b(Core\s*i[3579][\-\s]?\w*|i[3579][\-\s]\d{4,5}\w*|Ryzen\s*\d\s*\w*|Apple\s*M[1-4]\w*|M[1-4]\s*(?:Pro|Max)?)\b", re.I)
_RAM = re.compile(r"\b(\d{1,3})\s*GB\s*(?:DDR\d\w*\s*)?(?:RAM|Memory|DDR\d)", re.I)
_STORAGE = re.compile(r"\b(\d{3,4}\s*GB|\d\s*TB)\s*(?:NVMe\s*|PCIe\s*)?(SSD|HDD|NVMe)", re.I)


@dataclass
class ExtractedLine:
    description: str
    quantity: int
    unit_price: Decimal | None
    amount: Decimal | None
    brand: str | None = None
    model: str | None = None
    type_code: str | None = None
    processor: str | None = None
    ram: str | None = None
    storage: str | None = None
    warranty_months: int | None = None


@dataclass
class Extraction:
    text: str
    method: str
    header: dict[str, Any] = field(default_factory=dict)
    confidence: dict[str, str] = field(default_factory=dict)
    lines: list[ExtractedLine] = field(default_factory=list)
    serials: list[str] = field(default_factory=list)
    error: str | None = None


def money(value: str | None) -> Decimal | None:
    if not value:
        return None
    try:
        return Decimal(value.replace(",", "").strip()).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        return None


def parse_date(value: str | None) -> date | None:
    if not value:
        return None
    text = re.sub(r"\s+", " ", value.strip().replace(",", " "))
    if re.search(r"[A-Za-z]", text):
        # "21November2026" (OCR) -> "21 November 2026"
        text = re.sub(r"(?<=\d)(?=[A-Za-z])|(?<=[A-Za-z])(?=\d)", " ", text)
    for fmt in ("%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%d/%m/%y", "%d-%m-%y", "%Y-%m-%d", "%d %b %Y", "%d %B %Y", "%d-%b-%Y", "%d-%B-%Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


# ------------------------------------------------------------------------ text


def pdf_text(data: bytes) -> str:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted:
        try:
            reader.decrypt("")
        except Exception as exc:  # noqa: BLE001
            raise ValueError("The PDF is password protected") from exc
    pages = []
    for page in reader.pages[:30]:
        pages.append(page.extract_text() or "")
    return "\n".join(pages)


_ocr_engine: Any = None


def _rapid_engine() -> Any | None:
    """RapidOCR (pure pip, no system program), loaded once when first needed."""
    global _ocr_engine
    if _ocr_engine is None:
        try:
            from rapidocr_onnxruntime import RapidOCR  # type: ignore[import-not-found]

            # Lower score and a larger side limit keep small print and spaces that the defaults
            # drop on a full A4 page.
            _ocr_engine = RapidOCR(text_score=0.3, max_side_len=4500, width_height_ratio=14)
        except Exception:  # noqa: BLE001 - OCR is optional
            _ocr_engine = False
    return _ocr_engine or None


def _rapid_lines(engine: Any, image: Any) -> str:
    """Text of one page image, read left to right and top to bottom as printed rows."""
    boxes = engine(image)[0]
    items = []
    for box, text, _score in boxes or []:
        ys = [point[1] for point in box]
        xs = [point[0] for point in box]
        items.append((sum(ys) / 4, min(xs), max(ys) - min(ys), str(text)))
    items.sort(key=lambda it: it[0])
    rows: list[list[tuple[float, float, float, str]]] = []
    for item in items:
        if rows and abs(item[0] - rows[-1][0][0]) <= max(rows[-1][0][2], item[2]) * 0.6:
            rows[-1].append(item)
        else:
            rows.append([item])
    return "\n".join("  ".join(t for _, _, _, t in sorted(row, key=lambda it: it[1])) for row in rows)


def ocr_images(images: list[Any]) -> str | None:
    engine = _rapid_engine()
    if engine is not None:
        try:
            return "\n".join(_rapid_lines(engine, image) for image in images)
        except Exception:  # noqa: BLE001
            logger.exception("RapidOCR failed")
    try:
        import pytesseract  # type: ignore[import-not-found]

        return "\n".join(pytesseract.image_to_string(image) for image in images)
    except Exception:  # noqa: BLE001 - OCR is best effort
        return None


def ocr_text(data: bytes) -> str | None:
    """OCR for scanned invoices: pages are drawn to images and read by RapidOCR, or by
    Tesseract when that is what the server has. None when no OCR is installed."""
    try:
        import numpy as np  # type: ignore[import-not-found]
        import pypdfium2 as pdfium  # type: ignore[import-not-found]

        pdf = pdfium.PdfDocument(data)
        images = []
        for i in range(min(len(pdf), 10)):
            page = pdf[i]
            width, height = page.get_size()
            # About 3200 px on the long side reads small print well without making huge images.
            scale = max(1.0, min(4.0, 3200 / max(width, height)))
            images.append(np.array(page.render(scale=scale).to_pil().convert("RGB")))
        return ocr_images(images)
    except ImportError:
        pass
    except Exception:  # noqa: BLE001
        logger.exception("Could not draw the PDF pages for OCR")
        return None
    try:
        import pytesseract  # type: ignore[import-not-found]
        from pdf2image import convert_from_bytes  # type: ignore[import-not-found]

        images = convert_from_bytes(data, dpi=250, first_page=1, last_page=10)
        return "\n".join(pytesseract.image_to_string(img) for img in images)
    except Exception:  # noqa: BLE001
        return None


def ocr_image_file(data: bytes) -> str | None:
    """OCR for a photo or scan of a bill (JPG, PNG, WEBP...)."""
    try:
        import numpy as np  # type: ignore[import-not-found]
        from PIL import Image, ImageOps

        with Image.open(io.BytesIO(data)) as image:
            image = ImageOps.exif_transpose(image).convert("RGB")
            image.thumbnail((3200, 3200))
            return ocr_images([np.array(image)])
    except Exception:  # noqa: BLE001
        logger.exception("Could not read the bill image")
        return None


# ---------------------------------------------------------------------- fields


def _first(pattern: re.Pattern[str], text: str) -> str | None:
    match = pattern.search(text)
    return match.group(1).strip() if match else None


# Brands of parts inside a machine: named only when no other brand is on the line.
_COMPONENT_BRANDS = {"intel", "amd", "microsoft", "nvidia", "seagate", "wd", "western digital", "kingston", "sandisk", "crucial"}


def _brand(text: str) -> str | None:
    """The product's brand: the first one named, preferring the maker over a part's maker."""
    found: list[tuple[int, int, str]] = []
    for brand in BRANDS:
        match = re.search(rf"(?<![A-Za-z0-9]){re.escape(brand)}(?![A-Za-z0-9])", text, re.I)
        if match:
            found.append((match.start(), -len(brand), brand))
    if not found:
        return None
    makers = [f for f in found if f[2].lower() not in _COMPONENT_BRANDS]
    return sorted(makers or found)[0][2]


def _is_product(line: str) -> bool:
    """A line that names something bought: a known brand, or a product word."""
    lower = line.lower()
    return bool(_brand(line) or _type_code(line) or any(re.search(rf"\b{re.escape(w)}\b", lower) for w in PRODUCT_WORDS))


def _type_code(text: str) -> str | None:
    lower = text.lower()
    for code, words in TYPE_KEYWORDS:
        if any(w in lower for w in words):
            return code
    return None


def _warranty_months(text: str) -> int | None:
    match = _WARRANTY.search(text)
    if not match:
        return None
    number = int(match.group(1) or match.group(3))
    unit = (match.group(2) or match.group(4) or "").lower()
    return number * 12 if unit.startswith(("y", "yr")) else number


_MODEL_STOP = (
    r"[,(;|]| - |\bwith\b|\b(?:laptop|notebook|desktop|monitor|mouse|keyboard|printer|scanner|router|switch|"
    r"core|ryzen|intel|amd|apple|windows|win\s*\d+)\b|\bi[3579]-|\b\d+(?:\.\d+)?\s*(?:GB|TB|inch|in|\")\b|\d{2}(?:\.\d)?\s*(?:inch|\")"
)
_MODEL_TRAIL = re.compile(r"\s+(?:wireless|wired|optical|usb|bluetooth|led|lcd|full\s*hd|fhd|gaming|combo|new|black|silver|grey|gray|white)\s*$", re.I)


def _model(description: str, brand: str | None) -> str | None:
    if not brand:
        return None
    after = re.split(rf"\b{re.escape(brand)}\b", description, maxsplit=1, flags=re.I)
    if len(after) < 2:
        return None
    # The model ends where the product word or the first specification starts.
    model = re.split(_MODEL_STOP, after[1].strip(), maxsplit=1, flags=re.I)[0].strip(" -")
    for _ in range(3):
        trimmed = _MODEL_TRAIL.sub("", model).strip(" -")
        if trimmed == model:
            break
        model = trimmed
    return model[:100] or None


_PRODUCT_SPLIT = re.compile(
    r"(?i)(?<=[A-Za-z0-9])(laptop|notebook|desktop|monitor|mouse|keyboard|printer|scanner|router|projector)(?=[^a-z]|$|[A-Z])"
)


def respace_ocr(text: str) -> str:
    """OCR sometimes joins words ("DellP2422H24inchMonitor"). Put back the spaces that
    matter for reading an item: around brands, product words and units."""
    brands = sorted(BRANDS, key=len, reverse=True)
    brand_pattern = re.compile(r"(?<![A-Za-z])(" + "|".join(re.escape(b) for b in brands) + r")(?=[A-Z0-9])")
    fixed: list[str] = []
    for line in text.splitlines():
        line = brand_pattern.sub(r"\1 ", line)
        line = _PRODUCT_SPLIT.sub(lambda m: f" {m.group(1)}", line)
        line = re.sub(r"(?i)(laptop|notebook|desktop|monitor|mouse|keyboard|printer|scanner)(?=[A-Z0-9])", r"\1 ", line)
        line = re.sub(r"(?<=[a-z])(?=[A-Z]\d)", " ", line)  # ThinkPadE14 -> ThinkPad E14
        line = re.sub(r"(?i)\bGen(?=\d)", "Gen ", line)
        line = re.sub(r"(?<=[a-z])-(?=[A-Z])", " - ", line)
        line = re.sub(r"(\d)\s*(inch|in)\b", r"\1 inch", line, flags=re.I)
        line = re.sub(r"(?i)(\d)(inch)(?=[A-Za-z])", r"\1 \2 ", line)
        line = re.sub(r"(?i)(\d+\s*(?:GB|TB))(?=(?:RAM|SSD|HDD|NVMe|DDR\d|Memory|Storage))", r"\1 ", line)
        line = re.sub(r"(?i)(NVMe)(?=SSD)", r"\1 ", line)
        line = re.sub(r",(?=[A-Za-z])|(?<=\D),(?=\d)", ", ", line)  # not inside 58,900.00
        # Figures run into each other on some scans: "SSD2 Nos78,500.001,57,000.00".
        line = re.sub(r"(?<=\.\d{2})(?=\d)", " ", line)
        line = re.sub(r"(?i)(?<![\d.,])(\d{1,3})(Nos?|Pcs|Units?)(?=\d|\s|$)", r" \1 \2 ", line)
        line = re.sub(r"(?i)\b(Nos?|Pcs|Units?)(?=\d)", r"\1 ", line)
        line = re.sub(r"(?i)(?<=[A-Za-z])(?=\d{1,3}\s*(?:Nos?|Pcs|Units?)\b)", " ", line)
        line = re.sub(r"(?<=[A-Za-z])(?=\d+\s*(?:GB|TB)\b)", " ", line)
        line = re.sub(r"(?i)\b(RAM|Memory)(?=\d)", r"\1 ", line)
        fixed.append(line)
    return "\n".join(fixed)


def normalise_text(text: str) -> str:
    """OCR and some PDFs give full-width commas, colons and ligatures; make them plain."""
    text = unicodedata.normalize("NFKC", text)
    return text.replace(" ", " ").replace(" ", " ")


def rule_based(text: str) -> Extraction:
    text = normalise_text(text)
    result = Extraction(text=text, method="text")
    header, conf = result.header, result.confidence

    def put(key: str, value: Any, level: str = "high") -> None:
        if value not in (None, ""):
            header[key] = value
            conf[key] = level

    put("invoice_no", _first(_INVOICE_NO, text))
    put("po_number", _first(_PO_NO, text))
    for pattern in _DATE_LABELS:
        found = parse_date(_first(pattern, text))
        if found:
            put("invoice_date", found)
            break
    gstins = _GSTIN.findall(text)
    if gstins:
        put("vendor_gstin", gstins[0], "low" if len(set(gstins)) > 1 else "high")
    grand = [money(m) for m in _GRAND.findall(text)]
    if grand:
        put("grand_total", grand[-1])
    put("subtotal", money(_first(_SUBTOTAL, text)))
    tax_total = money(_first(_TAX_TOTAL, text))
    if tax_total is None:
        parts = [money(m) for m in _TAX_PART.findall(text)]
        parts = [p for p in parts if p is not None]
        if parts:
            put("tax_total", sum(parts, Decimal("0")), "low")
    else:
        put("tax_total", tax_total)
    warranty = _warranty_months(text)

    for block in item_blocks(text, _is_product):
        desc = re.sub(r"\s+", " ", block["description"]).strip()
        if len(desc) < 4 or re.search(r"\b(total|tax|gst|cgst|sgst|igst|round)\b", desc, re.I):
            continue
        qty, rate, amount = read_figures(block["figures"], block["region"])
        if qty is None and rate is None and amount is None:
            continue  # a product word in a heading or a note, not an item with figures
        brand = _brand(desc)
        storage = _STORAGE.search(desc)
        ram = _RAM.search(desc)
        result.lines.append(
            ExtractedLine(
                description=desc[:500],
                quantity=qty or 1,
                unit_price=rate,
                amount=amount,
                brand=brand,
                model=_model(desc, brand),
                type_code=_type_code(desc),
                processor=_first(_CPU, desc),
                ram=(f"{ram.group(1)} GB" if ram else None),
                storage=(re.sub(r"\s+", " ", storage.group(0)).strip() if storage else None),
                warranty_months=_warranty_months(block["region"]) or _warranty_months(desc) or warranty,
            )
        )
    result.serials = read_serials(text)
    vendor, level = read_vendor(text)
    if vendor and "vendor_name" not in header:
        put("vendor_name", vendor, level)
    return result


# ------------------------------------------------------------------- providers


def _local_http(text: str) -> Extraction | None:
    url = os.environ.get("INVOICE_AI_URL", "").strip()
    if not url:
        return None
    request = urllib.request.Request(url, data=json.dumps({"text": text[:60000]}).encode(), method="POST")
    request.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(request, timeout=60) as response:  # noqa: S310 - approved internal endpoint
        data = json.loads(response.read())
    result = Extraction(text=text, method="ai")
    for key in ("vendor_name", "vendor_gstin", "invoice_no", "po_number"):
        if data.get(key):
            result.header[key] = str(data[key])[:255]
            result.confidence[key] = "low"
    result.header["invoice_date"] = parse_date(data.get("invoice_date"))
    for key in ("subtotal", "tax_total", "grand_total"):
        result.header[key] = money(str(data.get(key) or ""))
    result.header = {k: v for k, v in result.header.items() if v not in (None, "")}
    for line in data.get("lines") or []:
        result.lines.append(
            ExtractedLine(
                description=str(line.get("description") or "")[:500],
                quantity=int(line.get("quantity") or 1),
                unit_price=money(str(line.get("unit_price") or "")),
                amount=money(str(line.get("amount") or "")),
                brand=line.get("brand"),
                model=line.get("model"),
                type_code=line.get("asset_type"),
                warranty_months=line.get("warranty_months"),
            )
        )
    result.serials = [str(s).upper() for s in data.get("serial_numbers") or []]
    return result


def extract(data: bytes) -> Extraction:
    """Read the PDF and map its fields. Never raises: a failure is reported in `error`."""
    try:
        text = pdf_text(data)
    except Exception as exc:  # noqa: BLE001
        return Extraction(text="", method="none", error=f"The PDF could not be read: {exc}"[:300])
    method = "text"
    if len(text.strip()) < 40:
        scanned = ocr_text(data)
        if not scanned or len(scanned.strip()) < 40:
            return Extraction(
                text=text,
                method="none",
                error="No text found: this looks like a scanned invoice and OCR is not installed. Enter the details by hand.",
            )
        text, method = respace_ocr(scanned), "ocr"
    result = rule_based(text)
    result.method = method
    provider = os.environ.get("INVOICE_AI_PROVIDER", "none").strip().lower()
    if provider == "local_http":
        try:
            ai = _local_http(text)
        except Exception as exc:  # noqa: BLE001 - fall back to the rule-based result
            logger.warning("Invoice AI provider failed: %s", exc)
            ai = None
        if ai is not None:
            # Rule-based fields found next to their labels win; the model fills the gaps.
            for key, value in ai.header.items():
                result.header.setdefault(key, value)
                result.confidence.setdefault(key, "low")
            if not result.lines:
                result.lines = ai.lines
            result.serials = result.serials or ai.serials
            result.method = f"{method}+ai"
    return result
