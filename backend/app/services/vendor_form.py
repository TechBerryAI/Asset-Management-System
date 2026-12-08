"""The bill format: the Add asset form for one asset type, laid out as a bill.

Every detail the form asks for appears on the bill with the same label ("Brand:",
"Cable type:" ...), so a vendor who follows it produces a bill that fills the form
when it is uploaded on Add asset.
"""

from __future__ import annotations

import io
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

INK = colors.HexColor("#1F3F54")
HEAD = colors.HexColor("#C9E7F2")
LINE = colors.HexColor("#8FB4CC")
SOFT = colors.HexColor("#F3F8FB")
MUTED = colors.HexColor("#4A6D82")

MAX_FIELDS = 60
MAX_TEXT = 80

# What the Add asset form asks for on every type; types add their own details after these.
BASE_FIELDS = [
    {"key": "brand", "label": "Brand", "group": "Basic details", "required": True},
    {"key": "model", "label": "Model", "group": "Basic details", "required": True},
    {"key": "serial_number", "label": "Serial number", "group": "Basic details", "required": True},
    {"key": "purchase_cost", "label": "Purchase cost", "group": "Basic details", "hint": "rate before GST, per unit"},
    {"key": "warranty_months", "label": "Warranty period", "group": "Basic details", "hint": "e.g. 3 Years"},
]


def clean_fields(raw: list[dict] | None) -> list[dict]:
    """The form fields sent by the page, trimmed to safe short text."""
    out: list[dict] = []
    for item in (raw or [])[:MAX_FIELDS]:
        key = str(item.get("key") or "").strip()[:40]
        label = str(item.get("label") or "").strip()[:MAX_TEXT]
        if not key or not label:
            continue
        out.append(
            {
                "key": key,
                "label": label,
                "group": str(item.get("group") or "").strip()[:MAX_TEXT] or "Details",
                "required": bool(item.get("required")),
                "hint": str(item.get("hint") or "").strip()[:MAX_TEXT],
            }
        )
    return out


def _styles():
    base = getSampleStyleSheet()
    body = ParagraphStyle("body", parent=base["BodyText"], fontSize=9.5, leading=13)
    return {
        "title": ParagraphStyle("t", parent=base["Title"], textColor=INK, fontSize=19, alignment=0, spaceAfter=2),
        "sub": ParagraphStyle("s", parent=body, fontSize=10.5, textColor=INK),
        "body": body,
        "small": ParagraphStyle("small", parent=body, fontSize=8.5, leading=11, textColor=MUTED),
        "h": ParagraphStyle("h", parent=base["Heading3"], textColor=INK, fontSize=11, spaceBefore=10, spaceAfter=3),
        "cell": ParagraphStyle("cell", parent=body, fontSize=9.5, leading=12),
        "label": ParagraphStyle("label", parent=body, fontSize=9.5, leading=12, textColor=INK, fontName="Helvetica-Bold"),
    }


def _box(rows: list[list], widths: list[float], header: bool = False) -> Table:
    table = Table(rows, colWidths=widths, repeatRows=1 if header else 0)
    style = [
        ("GRID", (0, 0), (-1, -1), 0.6, LINE),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]
    if header:
        style += [("BACKGROUND", (0, 0), (-1, 0), HEAD), ("TEXTCOLOR", (0, 0), (-1, 0), INK), ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"), ("FONTSIZE", (0, 0), (-1, -1), 9.5)]
    table.setStyle(TableStyle(style))
    return table


def _field_rows(fields: list[dict], st: dict) -> list[list]:
    """Two columns of 'Label:' with a blank to write in, like the form's own grid."""
    cells = []
    for f in fields:
        star = " *" if f.get("required") else ""
        hint = f"<br/><font size=7 color='#4A6D82'>{escape(f['hint'])}</font>" if f.get("hint") else ""
        cells.append(Paragraph(f"{escape(f['label'])}{star}:{hint}", st["label"]))
    rows: list[list] = []
    for i in range(0, len(cells), 2):
        pair = cells[i : i + 2]
        left = pair[0]
        right = pair[1] if len(pair) > 1 else ""
        rows.append([left, "", right, ""])
    return rows


def build_bill_format(asset_type_name: str | None, fields: list[dict] | None) -> bytes:
    st = _styles()
    fields = clean_fields(fields) or [dict(f) for f in BASE_FIELDS]
    # The page's own fields lead; the base ones are added only if it sent none of them.
    groups: dict[str, list[dict]] = {}
    for f in fields:
        groups.setdefault(f["group"], []).append(f)

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=14 * mm, bottomMargin=14 * mm,
        title=f"Bill format{' - ' + asset_type_name if asset_type_name else ''}",
    )
    full = 180 * mm
    scope = f" for {escape(asset_type_name)}" if asset_type_name else ""
    story = [
        Paragraph("BILL FORMAT", st["title"]),
        Paragraph(f"Asset registration details{scope}", st["sub"]),
        Spacer(1, 3 * mm),
        Paragraph(
            "Please prepare the bill in this format. Every detail below is asked for when we register the asset, "
            "so a bill that shows each of them under the same label can be uploaded and registered without re-typing. "
            "Fields marked * are required.",
            st["body"],
        ),
        Paragraph("Bill details", st["h"]),
    ]
    header_rows = [
        [Paragraph("Vendor name:", st["label"]), "", Paragraph("GSTIN:", st["label"]), ""],
        [Paragraph("Address:", st["label"]), "", Paragraph("Invoice No: *", st["label"]), ""],
        [Paragraph("Our PO No:", st["label"]), "", Paragraph("Invoice Date: *", st["label"]), ""],
    ]
    cw = [30 * mm, 60 * mm, 30 * mm, 60 * mm]
    t = _box(header_rows, cw)
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (0, -1), SOFT), ("BACKGROUND", (2, 0), (2, -1), SOFT)]))
    story.append(t)
    story.append(Paragraph("Invoice Date is used as the purchase date.", st["small"]))

    story.append(Paragraph("Item details (one block for each item)", st["h"]))
    for name, items in groups.items():
        block = [Paragraph(escape(name), ParagraphStyle("g", parent=st["label"], textColor=colors.white))]
        head = Table([[block[0]]], colWidths=[full])
        head.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), INK), ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))
        grid = _box(_field_rows(items, st), [38 * mm, 52 * mm, 38 * mm, 52 * mm])
        grid.setStyle(TableStyle([("BACKGROUND", (0, 0), (0, -1), SOFT), ("BACKGROUND", (2, 0), (2, -1), SOFT)]))
        story.append(KeepTogether([head, grid, Spacer(1, 3 * mm)]))

    money = _box(
        [
            [Paragraph(t_, st["label"]) for t_ in ("Sr", "Item", "Qty", "Rate (before GST)", "Amount")],
            ["1", "", "", "", ""],
            ["2", "", "", "", ""],
        ],
        [12 * mm, 84 * mm, 20 * mm, 36 * mm, 28 * mm],
        header=True,
    )
    story += [
        KeepTogether([Paragraph("Quantity and amount", st["h"]), money]),
        Spacer(1, 3 * mm),
        Paragraph("Serial No: (one for every unit, e.g. ABC123, ABC124)  *", st["label"]),
        Table([[""]], colWidths=[full], rowHeights=[10 * mm], style=TableStyle([("LINEBELOW", (0, 0), (-1, -1), 0.6, LINE)])),
        Spacer(1, 3 * mm),
        _box(
            [
                [Paragraph("Sub Total:", st["label"]), "", Paragraph("GST:", st["label"]), "", Paragraph("Grand Total:", st["label"]), ""],
            ],
            [24 * mm, 31 * mm, 18 * mm, 31 * mm, 28 * mm, 48 * mm],
        ),
        Paragraph("Notes", st["h"]),
        Paragraph(
            "• Write the label, a colon, then the value, for example  Brand: Dell.<br/>"
            "• Show the rate before GST on the item; show GST in the tax columns or the totals.<br/>"
            "• Write dates as dd/mm/yyyy. One invoice per file; send it as a PDF saved from your billing software "
            "or a clear scan.",
            st["body"],
        ),
    ]
    doc.build(story)
    return buf.getvalue()
