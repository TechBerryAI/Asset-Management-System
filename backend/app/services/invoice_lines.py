"""Reading the item rows of a vendor bill, whatever its layout.

Bills come as one-line rows, as tables whose cells the PDF reader returns one per line,
or as plain lines of text. An item starts at a line that names a product (a brand or a
product word). Its description runs over the lines that follow until the figures begin
(HSN code, quantity, rate, amounts). The figures are then read for the quantity, the
rate before tax and the amount. Serial numbers and vendor names are read here too.
"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

MONEY_CELL = re.compile(r"^(?:Rs\.?|INR|₹)?\s*\d[\d,]*\.\d{1,2}$", re.I)
MONEY_WHOLE = re.compile(r"^(?:Rs\.?|INR|₹)\s*\d[\d,]*(?:/-)?$|^\d[\d,]*/-$", re.I)
PERCENT = re.compile(r"^\d{1,2}(?:\.\d+)?\s*%$")
QTY_CELL = re.compile(r"^(\d{1,5})(?:\s*(?:Nos?\.?|Pcs\.?|Pieces?|Units?|Each|EA|Qty))?\.?$", re.I)
UNIT_WORD = re.compile(r"Nos?\.?|Pcs\.?|Pieces?|Units?|Each|EA", re.I)
HSN_CELL = re.compile(r"^\d{4,8}$")

STOP_LABEL = re.compile(
    r"^\s*(?:sub\s*-?\s*total|total|grand\s*total|taxable|cgst|sgst|igst|gst|round|amount\s*in\s*words|"
    r"bank|terms|declaration|for\s+\w+|authori[sz]ed|e\.?\s*&\s*o\.?\s*e)",
    re.I,
)
NOT_ITEM = re.compile(
    r"gstin|bill\s*to|ship\s*to|buyer|consignee|address|e-?mail|phone|mobile|tel\b|pan\b|invoice|date|state|place of supply",
    re.I,
)
SERIAL_LABEL = re.compile(
    r"(?:Serial\s*(?:No\.?|Number|Nos\.?)?s?|S\s*/\s*N|SL\s*\.?\s*NO|Service\s*Tag|IMEI(?:\s*\d)?|Sr\.?\s*No)\s*[:#.\-]*\s*",
    re.I,
)
SERIAL_TOKEN = re.compile(r"^[A-Z0-9][A-Z0-9\-]{4,29}$")
SERIAL_NOISE = {"NUMBER", "NUMBERS", "SERIAL", "SERIALS", "WARRANTY"}


def money(value: str | None) -> Decimal | None:
    if not value:
        return None
    cleaned = re.sub(r"(?:Rs\.?|INR|₹|/-)", "", value, flags=re.I).replace(",", "").strip()
    try:
        return Decimal(cleaned).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        return None


def is_money(token: str) -> bool:
    return bool(MONEY_CELL.match(token) or MONEY_WHOLE.match(token))


def is_numeric_cell(token: str) -> bool:
    return bool(is_money(token) or PERCENT.match(token) or QTY_CELL.match(token) or HSN_CELL.match(token) or token in {"-", "—", "NA", "N/A"})


# ---------------------------------------------------------------------- figures


def read_figures(tokens: list[str], region_text: str) -> tuple[int | None, Decimal | None, Decimal | None]:
    """(quantity, rate before tax, line amount) from the figure cells of one item."""
    qty: int | None = None
    labelled = re.search(r"\bQty\.?\s*[:\-]?\s*(\d{1,5})\b", region_text, re.I)
    if labelled:
        qty = int(labelled.group(1))
    monies: list[Decimal] = []
    for token in tokens:
        token = token.strip()
        if not token:
            continue
        if is_money(token):
            value = money(token)
            if value is not None:
                monies.append(value)
        elif qty is None:
            cell = QTY_CELL.match(token)
            has_unit = bool(UNIT_WORD.search(token))
            # A bare 4-8 digit number is an HSN/SAC code, not a quantity.
            if cell and (has_unit or len(cell.group(1)) <= 3) and int(cell.group(1)) > 0:
                qty = int(cell.group(1))
    rate_label = re.search(
        r"(?:unit\s*)?(?:price|rate)\s*[:\-]?\s*((?:Rs\.?|INR|₹)?\s*[\d,]+(?:\.\d{1,2})?(?:/-)?)", region_text, re.I
    )
    if not monies and rate_label:
        value = money(rate_label.group(1))
        if value is not None:
            monies.append(value)
    if not monies:
        return qty, None, None
    count = qty or 1
    # Rate x quantity = a later amount: that pairs the rate with its line amount.
    for i, rate in enumerate(monies):
        for later in monies[i + 1 :]:
            if abs(rate * count - later) <= Decimal("1.00"):
                return qty, rate, later
    if len(monies) == 1:
        return qty, monies[0], monies[0] * count if qty else None
    return qty, monies[0], monies[-1]


# ----------------------------------------------------------------------- blocks


_UNIT_OR_CURRENCY = re.compile(r"^(?:Rs\.?|INR|₹|Nos?\.?|Pcs\.?|Pieces?|Units?|Each|EA)$", re.I)


def split_row(line: str) -> tuple[str, list[str]]:
    """A one-line row: the description, then the trailing figure cells."""
    tokens = line.split()
    cut = len(tokens)
    # Walk back over figures, unit words ("Nos") and currency marks ("Rs.").
    while cut > 0 and (is_numeric_cell(tokens[cut - 1]) or _UNIT_OR_CURRENCY.match(tokens[cut - 1])):
        cut -= 1
    # A row of figures has an amount in it. A model number at the end of a description
    # ("Latitude 5450") is not a figure: the figures then come on the lines that follow.
    if not any(is_money(tok) for tok in tokens[cut:]):
        return " ".join(tokens), []
    return " ".join(tokens[:cut]), tokens[cut:]


def _starts_item(line: str, is_product) -> bool:
    return bool(is_product(line)) and not NOT_ITEM.search(line) and not STOP_LABEL.match(line)


def item_blocks(text: str, is_product) -> list[dict]:
    """[{description, figures, region}] for every product named on the bill."""
    lines = [ln.strip() for ln in text.splitlines()]
    lines = [ln for ln in lines if ln]
    blocks: list[dict] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        # A leading row number ("1", "1.", "1)") is not part of the description.
        stripped = re.sub(r"^\d{1,3}[.)]?\s+(?=[A-Za-z])", "", line)
        if not _starts_item(stripped, is_product):
            i += 1
            continue
        description, figures = split_row(stripped)
        parts = [description]
        j = i + 1
        # Description continues on following text lines until the figures begin.
        if not figures:
            while j < len(lines):
                nxt = lines[j]
                if is_numeric_cell(nxt) or STOP_LABEL.match(nxt) or SERIAL_LABEL.match(nxt):
                    break
                if re.match(r"^(?:qty|quantity|rate|price|unit|hsn)\b", nxt, re.I):
                    break
                if _starts_item(re.sub(r"^\d{1,3}[.)]?\s+(?=[A-Za-z])", "", nxt), is_product) and len(parts) >= 1 and re.match(r"^\d{1,3}[.)]?\s", nxt):
                    break  # the next numbered row
                parts.append(nxt)
                j += 1
        region = [ln for ln in lines[i:j]]
        # Figures: the cells after the description, up to the totals or the next item.
        k = j
        while k < len(lines):
            cell = lines[k]
            if STOP_LABEL.match(cell) or SERIAL_LABEL.match(cell):
                break
            if _starts_item(re.sub(r"^\d{1,3}[.)]?\s+(?=[A-Za-z])", "", cell), is_product):
                break
            if is_numeric_cell(cell) or re.match(r"^(?:qty|rate|unit|price)\b", cell, re.I):
                figures.append(cell)
                k += 1
                continue
            # Unlabelled text between cells (a unit name, a note) ends the figures.
            if figures:
                break
            k += 1
            if k - j > 3:
                break
        region_text = "\n".join(lines[i:k])
        blocks.append({"description": " ".join(parts), "figures": figures, "region": region_text})
        i = max(k, i + 1)
    return blocks


# ------------------------------------------------------------ labelled values


def read_labelled(text: str, labels: list[str]) -> dict[str, str]:
    """{label: value} for 'Label: value' written anywhere on the bill, the way the bill
    format asks. Several can share a line ("Brand: Dell   Model: P2422H")."""
    labels = sorted({label.strip() for label in labels if label.strip()}, key=len, reverse=True)
    if not labels:
        return {}
    squash = {re.sub(r"\s+", "", label).lower(): label for label in labels}
    alternation = "|".join(r"\s*".join(re.escape(word) for word in label.split()) for label in labels)
    pattern = re.compile(rf"(?<![A-Za-z])({alternation})\s*\*?\s*[:\-\u2013]\s*", re.I)
    found: dict[str, str] = {}
    for line in text.splitlines():
        matches = list(pattern.finditer(line))
        for i, match in enumerate(matches):
            end = matches[i + 1].start() if i + 1 < len(matches) else len(line)
            value = line[match.end() : end].strip(" \t,;|_")
            label = squash.get(re.sub(r"\s+", "", match.group(1)).lower())
            if label and value and not set(value) <= set("_-. "):
                found.setdefault(label, value)
    return found


# ---------------------------------------------------------------------- serials


def read_serials(text: str) -> list[str]:
    found: list[str] = []
    lines = text.splitlines()
    for index, line in enumerate(lines):
        for match in SERIAL_LABEL.finditer(line):
            rest = line[match.end():]
            if not rest.strip() and index + 1 < len(lines):
                rest = lines[index + 1]
            for token in re.split(r"[,;/\s]+", rest):
                token = token.strip(" .:()[]").upper()
                if token in SERIAL_NOISE or not SERIAL_TOKEN.match(token):
                    continue
                # A serial number has at least one digit; plain words are not serials.
                if not re.search(r"\d", token):
                    continue
                found.append(token)
    return list(dict.fromkeys(found))


# ----------------------------------------------------------------------- vendor

COMPANY_WORDS = re.compile(
    r"\b(?:pvt|private|ltd|limited|llp|inc|corp|enterprises?|traders?|solutions?|systems?|computers?|infotech|"
    r"technolog(?:y|ies)|electronics?|stores?|hub|mart|services?|agency|agencies|associates|international|"
    r"networks?|digital|infosystems?|retail)\b",
    re.I,
)
BUYER_CONTEXT = re.compile(r"bill\s*to|buyer|ship\s*to|consignee|sold\s*to|customer|billed\s*to", re.I)


TABLE_HEADER = re.compile(r"(?:qty|hsn|rate|amount|description|particulars|s\.?\s*no)", re.I)
GLUED_COMPANY = re.compile(r"(?:pvtltd|privatelimited|limited|ltd|llp|enterprises|traders|solutions|systems|computers|infotech|technologies)$", re.I)


def _segments(text: str) -> list[str]:
    """Lines of text, with side-by-side cells (OCR joins them with two spaces) taken apart."""
    out: list[str] = []
    for line in text.splitlines():
        out += [part.strip() for part in re.split(r"\s{2,}", line) if part.strip()]
    return out


def read_vendor(text: str) -> tuple[str | None, str]:
    """(vendor name, confidence): the seller is named in the heading, before the buyer."""
    lines = _segments(text)[:30]
    # OCR can run the words of a name together ("VisionInfotech"): split at lower-to-upper joins.
    lines = [re.sub(r"(?<=[a-z])(?=[A-Z])", " ", ln) if " " not in ln else ln for ln in lines]
    for ln in lines:
        if TABLE_HEADER.search(ln) and not COMPANY_WORDS.search(ln):
            continue
        if BUYER_CONTEXT.search(ln):
            break
        if re.match(r"^(?:tax\s*)?invoice\b|^bill\b|^cash\b|^original\b|^duplicate\b", ln, re.I):
            continue
        if (COMPANY_WORDS.search(ln) or GLUED_COMPANY.search(ln)) and not NOT_ITEM.search(ln) and len(ln) <= 90:
            return re.sub(r"^(?:m/s\.?|from:?)\s*", "", ln, flags=re.I)[:255], "low"
    for ln in lines[:6]:
        if TABLE_HEADER.search(ln):
            continue
        if re.match(r"^(?:tax\s*)?invoice\b|^bill\b|^cash\b|^original\b", ln, re.I) or NOT_ITEM.search(ln):
            continue
        if re.search(r"[A-Za-z]{3}", ln) and not re.search(r"\d{5,}", ln):
            return ln[:255], "low"
    return None, "low"
