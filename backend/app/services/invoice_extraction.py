"""Reading a vendor invoice PDF into fields (plan item 6). Provider-independent.

Text:   digital PDFs are read by position (pdfium text runs put back into printed rows), so a layout
        whose text was written out of order (a side panel, a table drawn column by column) still reads
        top to bottom, left to right. pypdf is the fallback. Scanned PDFs and photos go through RapidOCR
        (pure pip, no system program); Tesseract is used only when that is what the server has. OCR gives a
        score for every piece of text it reads, and that score is kept per field.
Fields: the built-in rule-based reader (labels such as "Invoice No", GSTIN, "Serial No") runs by default and
        never sends data anywhere. INVOICE_AI_PROVIDER=local_http sends the invoice text to INVOICE_AI_URL
        (an approved internal model server) and expects the JSON described in docs/INVOICE_IMPORT_GUIDE.md.
        No cloud AI provider is built in: choosing one is a management and IT-security decision.
Every field carries a confidence: "high" (found next to its label), "low" (guessed, or read unclearly by OCR)
or missing. The reader never "fixes" a figure: when the numbers of an invoice do not agree, the review step
(invoice_import.validate) says so.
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

from app.services.invoice_lines import item_blocks, read_customer, read_figures, read_serials, read_vendor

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
_CUR = r"(?:Rs\.?|INR|₹|US\$|USD|\$|EUR|€|GBP|£|AED)"
# An amount, with or without a currency mark in front. Never the "9" of "9%": a number followed by a percent sign is a rate.
_MONEY = r"(?:" + _CUR + r")?\s*(\d[\d,]*(?:\.\d{1,2})?)(?![\d,]*(?:\.\d+)?\s*%)"
_GSTIN = re.compile(r"\b(\d{2}[A-Z]{5}\d{4}[A-Z][A-Z\d]Z[A-Z\d])\b")
_REF = r"([A-Z0-9][A-Z0-9/\-_.]{1,40}[A-Z0-9])"
_INVOICE_NO_LABEL = r"(?:Tax\s*)?(?:Invoice|Bill|Inv)\s*(?:No\.?|Number|#)"
_INVOICE_NO = re.compile(_INVOICE_NO_LABEL + r"\s*[:\-.]?\s*" + _REF, re.I)
# The buyer's own order reference: "PO No", "Purchase Order No.", "Buyer's Order No. / PO Ref", "PO Reference", "Customer PO".
_PO_LABEL = (
    r"(?:Buyer'?s?\s*Order\s*(?:No\.?|Number)?(?:\s*/\s*P\.?\s?O\.?\s*(?:No\.?|Number|Ref(?:erence)?\.?)?)?"
    r"|Purchase\s*Order(?:\s*(?:No\.?|Number|#|Ref(?:erence)?\.?))?"
    r"|Customer\s*(?:P\.?\s?O\.?|Order)(?:\s*(?:No\.?|Number|#|Ref(?:erence)?\.?))?"
    r"|Your\s*Order\s*(?:No\.?|Number|Ref(?:erence)?\.?)"
    r"|P\.?\s?O\.?\s*(?:No\.?|Number|#|Ref(?:erence)?\.?))"
)
_PO_NO = re.compile(r"(?<![A-Za-z])" + _PO_LABEL + r"\s*[:\-#.]?\s*" + _REF, re.I)
_REF_VALUE = re.compile(_REF, re.I)
_DATE_VALUE = (
    r"(\d{1,2}[/\-.]\d{1,2}[/\-.](?:\d{4}|(?:20|19)\s\d{2}|\d{2})|\d{4}-\d{2}-\d{2}"
    r"|\d{1,2}(?:st|nd|rd|th)?[\s\-]*[A-Za-z]{3,9}\.?[\s\-,]*\d{4}|[A-Za-z]{3,9}\.?\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{4})"
)
# The invoice date is looked for under its own labels first; a bare "Date" comes last, and never the due date's.
_DATE_LABEL_TEXTS = (
    r"(?:Tax\s*)?Invoice\s*Date",
    r"Date\s*of\s*Invoice",
    r"Bill\s*Date",
    r"(?<![A-Za-z])(?<!Due\s)(?<!Order\s)(?<!Ship\s)(?<!Payment\s)(?<!Delivery\s)(?<!Expiry\s)(?<!Supply\s)Dated?(?!\s*of\s*(?:supply|order))",
)
_DUE_LABEL_TEXTS = (r"(?:Payment\s*)?Due\s*Date", r"Payment\s*Due(?:\s*On)?", r"Due\s*(?:On|By)", r"Pay(?:ment)?\s*By", r"Date\s*Due")
_DATE_LABELS = tuple(re.compile(label + r"\s*[:\-]?\s*" + _DATE_VALUE, re.I) for label in _DATE_LABEL_TEXTS)
_DUE_LABELS = tuple(re.compile(label + r"\s*[:\-]?\s*" + _DATE_VALUE, re.I) for label in _DUE_LABEL_TEXTS)
_DATE_VALUE_AT_START = re.compile(_DATE_VALUE)
# Rows are laid out over this many columns across the page width, so a block keeps its place when the text is read.
LAYOUT_COLUMNS = 120
_GRAND = re.compile(
    r"(?:Grand\s*Total|Invoice\s*(?:Total|Value)|Total\s*Invoice\s*(?:Value|Amount)|Total\s*Amount(?:\s*(?:Payable|After\s*Tax|Due))?"
    r"|(?:Net|Total|Balance)\s*(?:Payable|Due)|Amount\s*(?:Payable|Due))\s*(?:\(\s*" + _CUR + r"\s*\))?\s*[:\-]?\s*" + _MONEY,
    re.I,
)
# A plain "Total": only when nothing better is written, and never the Sub Total, a tax total or a column heading.
_BARE_TOTAL = re.compile(r"(?<![A-Za-z])(?<!Sub\s)(?<!Sub-)(?<!Line\s)Total\s*[:\-]?\s*" + _CUR + r"?\s*(\d[\d,]*\.\d{2})(?![\d,]*\s*%)", re.I)
_TAXABLE = re.compile(
    r"(?:(?:Total\s*)?Taxable\s*(?:Value|Amount|Amt)|Total\s*Amount\s*Before\s*Tax|Net\s*Taxable(?:\s*Value)?)\s*(?:\(\s*" + _CUR + r"\s*\))?\s*[:\-]?\s*" + _MONEY,
    re.I,
)
_SUBTOTAL = re.compile(r"(?:Sub\s*-?\s*Total|Items\s*Total|Total\s*Before\s*(?:Discount|Tax))\s*[:\-]?\s*" + _MONEY, re.I)
_TAX_TOTAL = re.compile(
    r"(?:Total\s*(?:Tax(?:\s*Amount)?|GST(?:\s*Amount)?)|Tax\s*Amount|GST\s*Total)\s*[:\-]?\s*" + _MONEY, re.I
)
_DISCOUNT = re.compile(r"(?:Total\s*)?Discount\s*(?:\(?\s*\d+(?:\.\d+)?\s*%\s*\)?)?\s*[:\-]?\s*(?:\(\s*-\s*\)|-)?\s*" + _MONEY, re.I)
_ROUND_OFF = re.compile(r"Round(?:ing)?\s*Off\s*[:\-]?\s*(\(\s*[+\-]\s*\)|[+\-])?\s*" + _MONEY, re.I)
_PAYMENT_TERMS = re.compile(r"Payment\s*Terms?\s*[:\-]\s*([^\n]{3,80}?)(?:\s{2,}|\n|$)", re.I)


def _tax_part(name: str) -> re.Pattern[str]:
    """'CGST 9%   9,000.00', 'CGST @ 9%  9,000.00', 'CGST (9%)  9,000.00', 'CGST  9,000.00' -> (rate, amount)."""
    return re.compile(
        rf"(?<![A-Za-z]){name}\b\s*(?:@|\(|:|-)?\s*(?:(\d{{1,2}}(?:\.\d+)?)\s*%)?\s*\)?\s*[:\-]?\s*"
        r"(?:Rs\.?|INR|₹)?\s*(\d[\d,]*(?:\.\d{1,2})?)(?![\d,]*(?:\.\d+)?\s*%)",
        re.I,
    )


_TAX_PARTS = {"cgst": _tax_part("CGST"), "sgst": _tax_part("SGST"), "igst": _tax_part("IGST")}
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
# Letters that OCR swaps with digits. One of them in the middle of a number is a reason to look again.
_OCR_AMBIGUOUS = re.compile(
    r"(?<=\d)[OoIlSsBbZ](?=\d)"  # a letter between digits: 2O26
    r"|(?<=[A-Za-z])[01](?=[A-Za-z])"  # a digit between letters: AB1CD
    # a group of only digits and confusable letters, with some of each: OO42, l042, B123
    r"|(?<![A-Za-z0-9])(?=[0-9OoIlSsBbZ]*\d)(?=[0-9OoIlSsBbZ]*[OoIlSsBbZ])[0-9OoIlSsBbZ]{3,}(?![A-Za-z0-9])"
)
OCR_LOW_SCORE = 0.88
OCR_POOR_SCAN = 0.85

CURRENCY_MARKS = (
    ("INR", re.compile(r"₹|\bRs\.?(?=\s*\d)|\bINR\b", re.I)),
    ("USD", re.compile(r"US\$|\$|\bUSD\b", re.I)),
    ("EUR", re.compile(r"€|\bEUR\b", re.I)),
    ("GBP", re.compile(r"£|\bGBP\b", re.I)),
    ("AED", re.compile(r"\bAED\b", re.I)),
)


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
    hsn: str | None = None
    discount_pct: Decimal | None = None
    # The serial numbers printed under this item; empty when the layout does not tie them to an item.
    serials: list[str] = field(default_factory=list)


@dataclass
class Extraction:
    text: str
    method: str
    header: dict[str, Any] = field(default_factory=dict)
    confidence: dict[str, str] = field(default_factory=dict)
    lines: list[ExtractedLine] = field(default_factory=list)
    serials: list[str] = field(default_factory=list)
    error: str | None = None
    # Not stored: the text each header value was read from, and for scans the OCR pieces with their scores.
    raw: dict[str, str] = field(default_factory=dict)
    ocr_boxes: list[tuple[str, float]] = field(default_factory=list)
    ocr_scores: dict[str, float] = field(default_factory=dict)
    ocr_mean: float | None = None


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
    # "21.11.20 26" (OCR put a space inside the year) -> "21.11.2026"
    text = re.sub(r"^(\d{1,2}[/\-.]\d{1,2}[/\-.])(20|19) (\d{2})$", r"\1\2\3", text)
    if re.search(r"[A-Za-z]", text):
        text = re.sub(r"(?<=\d)(st|nd|rd|th)\b", "", text)
        # "21November2026" (OCR) -> "21 November 2026"
        text = re.sub(r"(?<=\d)(?=[A-Za-z])|(?<=[A-Za-z])(?=\d)", " ", text)
        text = re.sub(r"\.(?=\s|$)", "", text)
        text = re.sub(r"\s+", " ", text).strip()
    for fmt in (
        "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%d/%m/%y", "%d-%m-%y", "%d.%m.%y", "%Y-%m-%d",
        "%d %b %Y", "%d %B %Y", "%d-%b-%Y", "%d-%B-%Y", "%b %d %Y", "%B %d %Y",
    ):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


# ------------------------------------------------------------------------ text


def _open_reader(data: bytes) -> Any:
    """The PDF reader; ValueError("The PDF is password protected") when it needs a password to be read."""
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted:
        try:
            opened = reader.decrypt("")  # pypdf answers 0 (not decrypted) rather than raising
        except Exception as exc:  # noqa: BLE001
            raise ValueError("The PDF is password protected") from exc
        if not opened:
            raise ValueError("The PDF is password protected")
    return reader


def pdf_text(data: bytes) -> str:
    """The PDF's own text in the order the file wrote it (pypdf). Kept as the fallback of pdf_rows."""
    reader = _open_reader(data)
    pages = []
    for page in reader.pages[:30]:
        pages.append(page.extract_text() or "")
    return "\n".join(pages)


def _page_rows(page: Any) -> list[str]:
    """The printed rows of one page: text runs (with their place on the page) put back in reading order.

    A run is a piece of text pdfium sees as one string. Runs that sit on the same line are joined, with two
    spaces where there is a visible gap (a new column), so a table row reads as one row.
    """
    width = max(float(page.get_size()[0]), 1.0)
    textpage = page.get_textpage()
    try:
        cells: list[tuple[float, float, float, float, str]] = []
        for index in range(textpage.count_rects()):
            left, bottom, right, top = textpage.get_rect(index)
            text = textpage.get_text_bounded(left, bottom, right, top).replace("\r", " ").replace("\n", " ").strip()
            if text:
                cells.append((left, bottom, right, top, text))
    finally:
        textpage.close()
    cells.sort(key=lambda c: -(c[1] + c[3]) / 2)
    rows: list[list[tuple[float, float, float, float, str]]] = []
    for cell in cells:
        if rows:
            first = rows[-1][0]
            overlap = min(first[3], cell[3]) - max(first[1], cell[1])
            if overlap >= 0.5 * min(first[3] - first[1], cell[3] - cell[1]):
                rows[-1].append(cell)
                continue
        rows.append([cell])
    out = []
    for row in rows:
        row.sort(key=lambda c: c[0])
        # Each run starts at its own column (the page is LAYOUT_COLUMNS wide), so text that is printed under a
        # label can be found under it again. Runs that touch are joined by one space, a visible gap by two.
        text = " " * int(row[0][0] / width * LAYOUT_COLUMNS) + row[0][4]
        for prev, cell in zip(row, row[1:]):
            minimum = 2 if cell[0] - prev[2] > 6 else 1
            text += " " * max(minimum, int(cell[0] / width * LAYOUT_COLUMNS) - len(text)) + cell[4]
        out.append(text.rstrip())
    return out


def pdf_rows(data: bytes) -> str:
    """Text of a digital PDF in printed order. Falls back to the file's own order when pdfium cannot give rows."""
    _open_reader(data)  # a password-protected file stops here, with its own message
    try:
        import pypdfium2 as pdfium  # type: ignore[import-not-found]

        document = pdfium.PdfDocument(data)
        try:
            pages = ["\n".join(_page_rows(document[i])) for i in range(min(len(document), 30))]
        finally:
            document.close()
        text = "\n".join(pages)
        if text.strip():
            return text
    except ImportError:
        pass
    except Exception:  # noqa: BLE001 - the reader below still works on most files
        logger.warning("pdfium could not give the rows of this PDF; using the PDF's own text order")
    return pdf_text(data)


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


def _rapid_read(engine: Any, image: Any) -> tuple[str, list[tuple[str, float]]]:
    """Text of one page image, read left to right and top to bottom as printed rows, and every piece with its score."""
    boxes = engine(image)[0]
    items = []
    pieces: list[tuple[str, float]] = []
    page_width = float(getattr(image, "shape", (0, 1))[1] or 1)
    for box, text, score in boxes or []:
        ys = [point[1] for point in box]
        xs = [point[0] for point in box]
        items.append((sum(ys) / 4, min(xs), max(ys) - min(ys), str(text), max(xs)))
        try:
            pieces.append((str(text), float(score)))
        except (TypeError, ValueError):
            pass
    items.sort(key=lambda it: it[0])
    rows: list[list[tuple[float, float, float, str, float]]] = []
    for item in items:
        if rows and abs(item[0] - rows[-1][0][0]) <= max(rows[-1][0][2], item[2]) * 0.6:
            rows[-1].append(item)
        else:
            rows.append([item])
    lines = []
    for row in rows:
        row.sort(key=lambda it: it[1])
        text = " " * int(row[0][1] / page_width * LAYOUT_COLUMNS) + row[0][3]
        for prev, item in zip(row, row[1:]):
            minimum = 2 if item[1] - prev[4] > 0.012 * page_width else 1
            text += " " * max(minimum, int(item[1] / page_width * LAYOUT_COLUMNS) - len(text)) + item[3]
        lines.append(text.rstrip())
    return "\n".join(lines), pieces


def _rapid_lines(engine: Any, image: Any) -> str:
    return _rapid_read(engine, image)[0]


def ocr_images_scored(images: list[Any]) -> tuple[str | None, list[tuple[str, float]]]:
    engine = _rapid_engine()
    if engine is not None:
        try:
            texts, pieces = [], []
            for image in images:
                text, boxes = _rapid_read(engine, image)
                texts.append(text)
                pieces += boxes
            return "\n".join(texts), pieces
        except Exception:  # noqa: BLE001
            logger.exception("RapidOCR failed")
    try:
        import pytesseract  # type: ignore[import-not-found]

        return "\n".join(pytesseract.image_to_string(image) for image in images), []
    except Exception:  # noqa: BLE001 - OCR is best effort
        return None, []


def ocr_images(images: list[Any]) -> str | None:
    return ocr_images_scored(images)[0]


# Pages are drawn about 3200 px on the long side: small print reads well and the images stay a sensible size.
OCR_LONG_SIDE = 3200
OCR_MAX_PIXELS = 40_000_000
OCR_MAX_PAGES = 10


def ocr_pdf(data: bytes) -> tuple[str | None, list[tuple[str, float]]]:
    """OCR for scanned invoices: pages are drawn to images and read by RapidOCR, or by Tesseract when that
    is what the server has. (None, []) when no OCR is installed or the pages cannot be drawn. Nothing is
    written to disk: the images only exist in memory."""
    try:
        import numpy as np  # type: ignore[import-not-found]
        import pypdfium2 as pdfium  # type: ignore[import-not-found]

        pdf = pdfium.PdfDocument(data)
        images = []
        for i in range(min(len(pdf), OCR_MAX_PAGES)):
            page = pdf[i]
            width, height = page.get_size()
            scale = max(0.25, min(4.0, OCR_LONG_SIDE / max(width, height, 1)))
            if width * height * scale * scale > OCR_MAX_PIXELS:  # a huge page must not become a huge image
                scale = (OCR_MAX_PIXELS / (width * height)) ** 0.5
            images.append(np.array(page.render(scale=scale).to_pil().convert("RGB")))
        return ocr_images_scored(images)
    except ImportError:
        pass
    except Exception:  # noqa: BLE001
        logger.exception("Could not draw the PDF pages for OCR")
        return None, []
    try:
        import pytesseract  # type: ignore[import-not-found]
        from pdf2image import convert_from_bytes  # type: ignore[import-not-found]

        images = convert_from_bytes(data, dpi=250, first_page=1, last_page=OCR_MAX_PAGES)
        return "\n".join(pytesseract.image_to_string(img) for img in images), []
    except Exception:  # noqa: BLE001
        return None, []


def ocr_text(data: bytes) -> str | None:
    return ocr_pdf(data)[0]


def ocr_image_file(data: bytes) -> str | None:
    """OCR for a photo or scan of a bill (JPG, PNG, WEBP...)."""
    return ocr_image_scored(data)[0]


def ocr_image_scored(data: bytes) -> tuple[str | None, list[tuple[str, float]]]:
    try:
        import numpy as np  # type: ignore[import-not-found]
        from PIL import Image, ImageOps

        with Image.open(io.BytesIO(data)) as image:
            image = ImageOps.exif_transpose(image).convert("RGB")
            image.thumbnail((OCR_LONG_SIDE, OCR_LONG_SIDE))
            return ocr_images_scored([np.array(image)])
    except Exception:  # noqa: BLE001
        logger.exception("Could not read the bill image")
        return None, []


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
    names_a_kind = any(w in lower for _, words in TYPE_KEYWORDS for w in words)
    return bool(_brand(line) or names_a_kind or any(re.search(rf"\b{re.escape(w)}\b", lower) for w in PRODUCT_WORDS))


# Things sold for a laptop, monitor, mouse or keyboard that are not one: "Laptop Bag", "Mouse Pad", "Charger for laptop".
_ACCESSORY = (
    r"(?:bags?|sleeves?|cases?|covers?|batter(?:y|ies)|chargers?|adapters?|stands?|mounts?|arms?|pads?|skins?|cables?|"
    r"docks?|docking(?:\s+stations?)?|cleaners?|locks?|risers?|holders?)"
)
_TITLE_END = re.compile(r"[,;|\n(]| with | including | incl\.? ")


def _is_accessory(text: str, words: tuple[str, ...]) -> bool:
    """The item's name (the text before the first comma or "with") is an accessory of this kind, not the kind itself."""
    title = _TITLE_END.split(text, 1)[0]
    kind = "|".join(re.escape(w) for w in words)
    return bool(
        re.search(rf"\b(?:{kind})s?\s+{_ACCESSORY}\b", title)
        or re.search(rf"\b{_ACCESSORY}\b[^,;|]*\bfor\b[^,;|]*(?:{kind})", title)
    )


def _type_code(text: str) -> str | None:
    """The kind of item a description names (LAPTOP, DESKTOP, MONITOR, MOUSE, KEYBOARD), or None when it is not one of
    these or cannot be told with confidence: an accessory ("Laptop Bag") or a combined set ("Keyboard and Mouse")."""
    lower = text.lower()
    for code, words in TYPE_KEYWORDS:
        if not any(w in lower for w in words):
            continue
        if _is_accessory(lower, words):
            continue
        if code in ("MOUSE", "KEYBOARD") and "mouse" in lower and "keyboard" in lower:
            return None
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


# "52.000.00", "1.18.000.00": a figure cannot have two decimal points, so every point but the last is a comma
# that the scan lost. A date such as 21.11.26 is not touched (its middle part has two digits, its last four or two
# with no three-digit group).
_THOUSANDS_DOT = re.compile(r"(?<![\d.,])\d{1,3}(?:\.\d{2})?\.\d{3}\.\d{2}(?!\d|\.\d)")


def _thousands_comma(match: re.Match[str]) -> str:
    head, _, paise = match.group(0).rpartition(".")
    return head.replace(".", ",") + "." + paise


def respace_ocr(text: str) -> str:
    """OCR sometimes joins words ("DellP2422H24inchMonitor"). Put back the spaces that
    matter for reading an item: around brands, product words and units."""
    brands = sorted(BRANDS, key=len, reverse=True)
    brand_pattern = re.compile(r"(?<![A-Za-z])(" + "|".join(re.escape(b) for b in brands) + r")(?=[A-Z0-9])")
    fixed: list[str] = []
    for line in text.splitlines():
        line = _THOUSANDS_DOT.sub(_thousands_comma, line)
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
        # (a date such as 21.11.2026 is matched first and kept whole)
        line = re.sub(r"\b\d{1,2}\.\d{1,2}\.\d{4}\b|(?<=\.\d{2})(?=\d)", lambda m: m.group(0) or " ", line)
        line = re.sub(r"(?i)(?<![\d.,])(\d{8})(\d{1,3})(?=\s*(?:Nos?|Pcs|Units?)\b)", r"\1 \2", line)  # an 8-digit HSN glued to the quantity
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
    text = text.replace(" ", " ").replace(" ", " ").replace(" ", " ")
    return text.replace("’", "'").replace("‘", "'")


def _matches(pattern: re.Pattern[str], text: str, *, decimals: bool = False) -> list[tuple[Decimal, str]]:
    """Every (amount, text it was read from) the pattern finds. `decimals`: only figures written with paise."""
    found = []
    for match in pattern.finditer(text):
        raw = match.group(match.lastindex or 1)
        if decimals and "." not in raw:
            continue
        value = money(raw)
        if value is not None:
            found.append((value, raw))
    return found


def _first_with_digit(pattern: re.Pattern[str], text: str) -> str | None:
    """The first reference after its label that has a digit in it: a label with no value is followed by
    the next label ("Invoice No" then "Date"), and that must not be read as the number."""
    for match in pattern.finditer(text):
        value = match.group(1).strip(" .-/")
        if re.search(r"\d", value):
            return value
    return None


def _below_label(label_texts: tuple[str, ...] | str, value: re.Pattern[str], text: str, *, digits: bool = True) -> str | None:
    """A value printed under its label (a panel with "Invoice #" and the number below it), or after it on the
    row. The rows keep their columns, so what counts is the text that sits in the label's own column."""
    labels = [re.compile(t, re.I) for t in ((label_texts,) if isinstance(label_texts, str) else label_texts)]
    rows = text.splitlines()
    for r, row in enumerate(rows):
        for label in labels:
            for match in label.finditer(row):
                start, end = match.start(), max(match.end(), match.start() + 1)
                for below in rows[r + 1 : r + 4]:
                    for seg in re.finditer(r"\S+(?: \S+)*", below):
                        if seg.start() <= end + 2 and seg.end() >= start - 2:
                            found = value.match(seg.group(0))
                            if found and (not digits or re.search(r"\d", found.group(0))):
                                return found.group(1) if value.groups else found.group(0)
    return None


def _find_date(patterns: tuple[re.Pattern[str], ...], text: str, label_texts: tuple[str, ...] = ()) -> tuple[date, str] | None:
    for pattern in patterns:
        for match in pattern.finditer(text):
            found = parse_date(match.group(1))
            if found:
                return found, match.group(1)
    raw = _below_label(label_texts, _DATE_VALUE_AT_START, text) if label_texts else None
    found = parse_date(raw)
    return (found, raw) if found and raw else None


def _currency(text: str, has_gstin: bool) -> tuple[str, str] | None:
    """(code, confidence) when the invoice says what money it is in. A GSTIN means rupees."""
    stated = re.search(r"\bCurrency\s*[:\-]?\s*(INR|USD|EUR|GBP|AED)\b", text, re.I)
    if stated:
        return stated.group(1).upper(), "high"
    counts = sorted(((len(pattern.findall(text)), code) for code, pattern in CURRENCY_MARKS), reverse=True)
    if counts[0][0] and (counts[0][0] > counts[1][0]):
        return counts[0][1], "high"
    if has_gstin:
        return "INR", "high"
    return None


def rule_based(text: str) -> Extraction:
    text = normalise_text(text)
    result = Extraction(text=text, method="text")
    header, conf = result.header, result.confidence

    def put(key: str, value: Any, level: str = "high", raw: str | None = None) -> None:
        if value not in (None, ""):
            header[key] = value
            conf[key] = level
            result.raw[key] = raw if raw is not None else str(value)

    put("invoice_no", _first_with_digit(_INVOICE_NO, text) or _below_label(_INVOICE_NO_LABEL, _REF_VALUE, text))
    put("po_number", _first_with_digit(_PO_NO, text) or _below_label(_PO_LABEL, _REF_VALUE, text))
    found = _find_date(_DATE_LABELS, text, _DATE_LABEL_TEXTS)
    if found:
        put("invoice_date", found[0], raw=found[1])
    due = _find_date(_DUE_LABELS, text, _DUE_LABEL_TEXTS)
    if due:
        put("due_date", due[0], raw=due[1])
    terms = _PAYMENT_TERMS.search(text)
    if terms:
        header["payment_terms"] = terms.group(1).strip(" .,;")[:80]

    # The two parties. The buyer's block is read first so its GSTIN is never taken for the vendor's.
    customer_name, customer_gstin = read_customer(text)
    if customer_name:
        put("customer_name", customer_name, "low")
    if customer_gstin:
        put("customer_gstin", customer_gstin)
    gstins = _GSTIN.findall(text)
    vendor_gstin = next((g for g in gstins if g != customer_gstin), None)
    if vendor_gstin:
        marker = re.search(r"bill(?:ed)?\s*to|buyer|ship\s*to|consignee|sold\s*to", text, re.I)
        before_buyer = not marker or text.find(vendor_gstin) < marker.start()
        put("vendor_gstin", vendor_gstin, "high" if (customer_gstin or before_buyer) else "low")
    currency = _currency(text, bool(gstins))
    if currency:
        put("currency", currency[0], currency[1])

    # Amounts. The last label of each kind wins: the totals are written at the bottom.
    grand = _matches(_GRAND, text) or _matches(_BARE_TOTAL, text)
    if grand:
        put("grand_total", grand[-1][0], raw=grand[-1][1])
    taxable = _matches(_TAXABLE, text)
    gross = _matches(_SUBTOTAL, text)
    discount = _matches(_DISCOUNT, text, decimals=True)
    if gross:
        header["gross_subtotal"] = gross[-1][0]
    if discount:
        header["discount"] = discount[-1][0]
    if taxable:
        put("subtotal", taxable[-1][0], raw=taxable[-1][1])
    elif gross and discount:
        put("subtotal", gross[-1][0] - discount[-1][0], "low", raw=gross[-1][1])
    elif gross:
        put("subtotal", gross[-1][0], raw=gross[-1][1])
    parts = {}
    for key, pattern in _TAX_PARTS.items():
        options = []
        for match in pattern.finditer(text):
            amount = money(match.group(2))
            if amount is not None:
                options.append((amount, match.group(1), match.group(2)))
        if options:
            amount, rate, raw = max(options, key=lambda o: o[0])
            parts[key] = amount
            put(key, amount, raw=raw)
            if rate:
                header[f"{key}_rate"] = Decimal(rate).normalize()
    tax_total = _matches(_TAX_TOTAL, text, decimals=True)
    if tax_total:
        put("tax_total", tax_total[-1][0], raw=tax_total[-1][1])
    elif parts:
        put("tax_total", sum(parts.values(), Decimal("0")), "low")
    rounding = _ROUND_OFF.search(text)
    if rounding and "." in rounding.group(2):
        amount = money(rounding.group(2))
        if amount is not None:
            header["round_off"] = -amount if rounding.group(1) and "-" in rounding.group(1) else amount

    all_warranty = _warranty_months(text)
    blocks = item_blocks(text, _is_product)
    for block in blocks:
        desc = re.sub(r"\s+", " ", block["description"]).strip()
        if len(desc) < 4 or re.search(r"\b(total|tax|gst|cgst|sgst|igst|round)\b", desc, re.I):
            continue
        qty, rate, amount = read_figures(block["figures"], block["region"])
        if qty is None and rate is None and amount is None:
            continue  # a product word in a heading or a note, not an item with figures
        brand = _brand(desc)
        storage = _STORAGE.search(desc)
        ram = _RAM.search(desc)
        # A discount percentage is only believed when it explains the difference between qty x rate and the amount.
        discount_pct = None
        if qty and rate is not None and amount is not None and abs(rate * qty - amount) > Decimal("1.00"):
            for token in block["figures"]:
                if re.fullmatch(r"\d{1,2}(?:\.\d+)?\s*%", token.strip()):
                    pct = Decimal(token.strip().rstrip("%").strip())
                    if abs(rate * qty * (Decimal(100) - pct) / 100 - amount) <= Decimal("1.00"):
                        discount_pct = pct
                        break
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
                # The warranty written for this item; a single statement for the whole bill only counts when there is one item.
                warranty_months=_warranty_months(block["region"])
                or _warranty_months(block.get("tail", ""))
                or _warranty_months(desc)
                or (all_warranty if len(blocks) == 1 else None),
                hsn=next((t for t in block["figures"] if re.fullmatch(r"\d{4}|\d{6}|\d{8}", t.strip())), None),
                discount_pct=discount_pct,
                serials=read_serials(block["region"] + "\n" + block.get("tail", "")),
            )
        )
    result.serials = read_serials(text)
    vendor, level = read_vendor(text)
    if vendor and "vendor_name" not in header:
        put("vendor_name", vendor, level)
    return result


def looks_like_invoice(result: Extraction) -> bool:
    """An invoice has at least two of: a number, a date, a total, a tax number, an item. One is enough when the page says "invoice"."""
    header = result.header
    signals = sum(
        1
        for present in (
            "invoice_no" in header,
            "invoice_date" in header,
            "grand_total" in header or "subtotal" in header or "tax_total" in header,
            "vendor_gstin" in header,
            bool(result.lines),
            bool(result.serials),
        )
        if present
    )
    return signals >= 2 or (signals == 1 and bool(re.search(r"\binvoice\b", result.text, re.I)))


def apply_ocr_scores(result: Extraction) -> None:
    """Use what the OCR engine says about how sure it was. A value read from a piece of text that the engine
    scored low is marked low, and so is a number that has a letter OCR often swaps for a digit in the middle.
    Nothing is corrected here: a doubtful value stays as read and is shown for a person to check."""
    boxes = result.ocr_boxes
    if boxes:
        result.ocr_mean = round(sum(score for _, score in boxes) / len(boxes), 3)
        if result.ocr_mean < OCR_POOR_SCAN:
            # A poor scan: even a figure with a good score may be a swapped digit, so nothing is trusted.
            for key in result.confidence:
                result.confidence[key] = "low"
        flat = [(re.sub(r"\s+", "", text).lower(), score) for text, score in boxes]
        for key, raw in result.raw.items():
            needle = re.sub(r"\s+", "", raw).lower()
            scores = [score for text, score in flat if needle and needle in text]
            if not scores:
                continue
            score = min(scores)
            result.ocr_scores[key] = round(score, 3)
            if key in result.confidence and score < OCR_LOW_SCORE:
                result.confidence[key] = "low"
    for key in ("invoice_no", "po_number", "vendor_gstin"):
        raw = result.raw.get(key)
        if raw and _OCR_AMBIGUOUS.search(raw):
            result.confidence[key] = "low"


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


NOT_AN_INVOICE = (
    "This does not look like an invoice: no invoice number, date, total or tax number could be found. "
    "Upload the vendor's invoice, or enter the details by hand."
)


def extract(data: bytes) -> Extraction:
    """Read the PDF and map its fields. Never raises: a failure is reported in `error`, in words a user can act on."""
    try:
        text = pdf_rows(data)
    except ValueError as exc:  # our own message: the PDF has a password
        return Extraction(text="", method="none", error=f"{exc}. Remove the password and upload it again, or enter the details by hand.")
    except Exception:  # noqa: BLE001 - the reason goes to the log, not to the user
        logger.warning("A PDF could not be read", exc_info=True)
        return Extraction(
            text="", method="none", error="The PDF could not be opened. It may be damaged. Upload a fresh copy, or enter the details by hand."
        )
    method = "text"
    boxes: list[tuple[str, float]] = []
    if len(text.strip()) < 40:
        try:
            scanned, boxes = ocr_pdf(data)
        except Exception:  # noqa: BLE001 - a failing OCR engine must not fail the upload
            logger.warning("OCR failed", exc_info=True)
            scanned, boxes = None, []
        if not scanned or len(scanned.strip()) < 40:
            return Extraction(
                text=text,
                method="none",
                error="No text found: this looks like a scanned invoice that could not be read automatically. Enter the details by hand.",
            )
        text, method = respace_ocr(scanned), "ocr"
    result = rule_based(text)
    result.method = method
    result.ocr_boxes = boxes
    if method == "ocr":
        apply_ocr_scores(result)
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
    if not looks_like_invoice(result):
        result.header, result.confidence, result.raw, result.lines, result.serials = {}, {}, {}, [], []
        result.error = NOT_AN_INVOICE
    return result
