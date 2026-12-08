"""Synthetic invoice corpus for testing the invoice import (plan item 6).

EVERY document here is made up. The vendors and customers are fictional, the GSTINs are placeholders that
contain the word TEST, the bank accounts are not real, and each page says so in its footer. Nothing is copied
from a real invoice. The expected values in manifest.json are computed from the same figures that are drawn.

Run (from any folder):  python generate_invoices.py
It writes the PDFs and manifest.json beside this file. The output is repeatable: the same input gives the same bytes.
"""

from __future__ import annotations

import io
import json
import random
import textwrap
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal as D
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

HERE = Path(__file__).resolve().parent
CENT = D("0.01")
SYNTHETIC = "SYNTHETIC TEST DOCUMENT - fictional parties and placeholder identifiers - not a real bill"


def q(value: D) -> D:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def inr(value: D) -> str:
    """Indian digit grouping: 1,18,000.00"""
    whole, frac = f"{abs(q(value)):.2f}".split(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ",".join(groups + [tail])
    return f"{'-' if value < 0 else ''}{whole}.{frac}"


def western(value: D) -> str:
    return f"{q(value):,.2f}"


# --------------------------------------------------------------------------------------- the made-up parties
@dataclass
class Party:
    name: str
    lines: list[str]
    gstin: str | None = None
    email: str | None = None
    phone: str | None = None


KESTRELON = Party("Kestrelon Demo Traders Pvt Ltd", ["Unit 4, Sample Industrial Estate", "Pune, Maharashtra 411001"], "27TESTK1001A1Z1", "billing@kestrelon-demo.invalid", "+91 20 5550 0101")
VALDORA = Party("Valdora Test Systems LLP", ["Plot 12, Demo Tech Park", "Bengaluru, Karnataka 560001"], "29TESTV2002B1Z2", "accounts@valdora-test.invalid", "+91 80 5550 0202")
PELMOOR = Party("Pelmoor Mock Infotech Pvt Ltd", ["12 Specimen Road", "Pune, Maharashtra 411002"], "27TESTP3003C1Z3", "sales@pelmoor-mock.invalid", "+91 20 5550 0303")
OMBRIX = Party("Ombrix Sample Electronics Pvt Ltd", ["8-2-100 Fictional Layout", "Hyderabad, Telangana 500001"], "36TESTO4004D1Z4", "orders@ombrix-sample.invalid", "+91 40 5550 0404")
BRINDLE = Party("Brindle Demo Computers", ["27 Placeholder Street", "Chennai, Tamil Nadu 600001"], "33TESTB5005E1Z5", "care@brindle-demo.invalid", "+91 44 5550 0505")
QUILLON = Party("Quillon Demo Cloud Inc", ["500 Example Avenue, Suite 9", "Austin, TX 78701, USA"], None, "ar@quillon-demo.invalid", "+1 512 555 0606")

ORCHID = Party("Orchid Test Industries Pvt Ltd", ["Tower 3, Sample Business Park", "Mumbai, Maharashtra 400001"], "27TESTC9001F1Z6")
LOTUS = Party("Lotus Sample Services Pvt Ltd", ["14 Specimen Nagar", "Chennai, Tamil Nadu 600002"], "33TESTC9002G1Z7")
JACARANDA = Party("Jacaranda Demo Labs Pvt Ltd", ["5th Floor, Mock Towers", "Bengaluru, Karnataka 560002"], "29TESTC9003H1Z8")
AMBER = Party("Amberfield Sample Corp", ["1200 Placeholder Blvd", "Denver, CO 80202, USA"])


@dataclass
class Line:
    desc: str
    qty: int
    rate: D
    hsn: str = ""
    disc_pct: D = D("0")
    serials: list[str] = field(default_factory=list)
    warranty: str = ""
    asset: bool = True  # False for a service or a charge: no unit should be made from it

    @property
    def gross(self) -> D:
        return q(self.rate * self.qty)

    @property
    def discount(self) -> D:
        return q(self.gross * self.disc_pct / 100)

    @property
    def taxable(self) -> D:
        return self.gross - self.discount


@dataclass
class Spec:
    key: str
    kind: str
    vendor: Party
    customer: Party
    ship_to: Party | None
    invoice_no: str | None
    invoice_date: date
    due_date: date | None
    po_number: str | None
    lines: list[Line]
    gst_rate: D = D("18")
    tax: str = "intra"  # intra = CGST + SGST, inter = IGST, none = no tax
    currency: str = "INR"
    date_fmt: str = "%d/%m/%Y"
    labels: dict = field(default_factory=dict)
    payment_terms: str = "Net 15 days"
    round_off: bool = False
    override: dict = field(default_factory=dict)  # figures printed on purpose in the wrong way (for the mismatch invoice)

    # ---- the arithmetic, done once, and used both to draw the invoice and to say what it should read as
    @property
    def gross(self) -> D:
        return sum((ln.gross for ln in self.lines), D("0"))

    @property
    def discount(self) -> D:
        return sum((ln.discount for ln in self.lines), D("0"))

    @property
    def taxable(self) -> D:
        return self.gross - self.discount

    def line_tax(self, ln: Line) -> tuple[D, D, D]:
        if self.tax == "none":
            return D("0"), D("0"), D("0")
        if self.tax == "inter":
            return D("0"), D("0"), q(ln.taxable * self.gst_rate / 100)
        half = self.gst_rate / 2
        return q(ln.taxable * half / 100), q(ln.taxable * half / 100), D("0")

    @property
    def cgst(self) -> D:
        return sum((self.line_tax(ln)[0] for ln in self.lines), D("0"))

    @property
    def sgst(self) -> D:
        return sum((self.line_tax(ln)[1] for ln in self.lines), D("0"))

    @property
    def igst(self) -> D:
        return sum((self.line_tax(ln)[2] for ln in self.lines), D("0"))

    @property
    def tax_total(self) -> D:
        return self.cgst + self.sgst + self.igst

    @property
    def round_amount(self) -> D:
        if not self.round_off:
            return D("0")
        exact = self.taxable + self.tax_total
        return q(exact.quantize(D("1"), rounding=ROUND_HALF_UP) - exact)

    @property
    def grand(self) -> D:
        return self.taxable + self.tax_total + self.round_amount

    def fmt(self, v: D) -> str:
        return western(v) if self.currency != "INR" else inr(v)

    def money(self, v: D) -> str:
        return {"INR": "", "USD": "$ "}.get(self.currency, "") + self.fmt(v)

    def dt(self, d: date | None) -> str:
        return d.strftime(self.date_fmt) if d else ""

    def label(self, key: str, default: str) -> str:
        return self.labels.get(key, default)


# ------------------------------------------------------------------------------------------ the invoices
def laptop(desc, qty, rate, serials, warranty, hsn="84713010", disc=D("0")):
    return Line(desc, qty, D(rate), hsn, D(disc), serials, warranty)


SPECS: list[Spec] = [
    Spec(
        "inv_a_text_standard", "text, standard layout, CGST + SGST, several items", KESTRELON, ORCHID, ORCHID,
        "INV-2026-0042", date(2026, 11, 12), date(2026, 11, 27), "PO-2026-1187",
        [
            laptop("Dell Latitude 5450 Laptop, Intel Core i5-1335U, 16 GB RAM, 512 GB SSD", 2, "40000", ["ZK4A1001", "ZK4A1002"], "3 Years on-site warranty"),
            Line("Dell P2422H 24 inch Monitor", 2, D("9000"), "85285200", serials=["CNKA2001", "CNKA2002"], warranty="3 Years warranty"),
            Line("Logitech M221 Wireless Mouse", 4, D("500"), "84716060"),
        ],
        labels={"invoice_no": "Invoice No", "date": "Invoice Date", "due": "Due Date", "po": "PO No"},
    ),
    Spec(
        "inv_b_text_sidepanel", "text, side panel layout drawn out of reading order, discount, CGST + SGST", VALDORA, JACARANDA, None,
        "VTS-26-00317", date(2026, 11, 5), date(2026, 11, 20), "4500012345",
        [
            laptop("Lenovo ThinkPad E14 Gen 5 Laptop, AMD Ryzen 5 7530U, 16 GB RAM, 512 GB SSD", 3, "55000", ["PF3A0001", "PF3A0002", "PF3A0003"], "36 months warranty", disc="5"),
            Line("Logitech K120 Wired Keyboard", 6, D("650"), "84716090"),
        ],
        date_fmt="%d-%b-%Y", payment_terms="Net 15 days",
        labels={"invoice_no": "Invoice #", "date": "Date", "due": "Due Date", "po": "Purchase Order No."},
    ),
    Spec(
        "inv_c_gst_cgst_sgst", "text, GST table with per-line CGST and SGST, HSN/SAC, a service line", PELMOOR, ORCHID, ORCHID,
        "PMI/26-27/0188", date(2026, 11, 14), date(2026, 12, 14), "ORC/PO/2026/771",
        [
            laptop("HP ProBook 450 G10 Laptop, Intel Core i5-1335U, 16GB DDR4 RAM, 512GB NVMe SSD, Windows 11 Pro", 1, "58900", ["5CGTEST001"], "3 Years on-site warranty", hsn="847130"),
            Line("HP P24h G5 24 inch Monitor", 2, D("8950"), "852852", serials=["CNC5TEST01", "CNC5TEST02"], warranty="3 Years warranty"),
            Line("Installation and configuration charges", 1, D("2000"), "998313", asset=False),
        ],
        date_fmt="%d %B %Y", payment_terms="30 days from invoice date",
        labels={"invoice_no": "Invoice Number", "date": "Invoice Date", "due": "Payment Due Date", "po": "Buyer's Order No. / PO Ref"},
    ),
    Spec(
        "inv_d_gst_igst", "text, inter-state invoice with IGST only, rupee sign, round off", OMBRIX, ORCHID, ORCHID,
        "OSE/26-27/1203", date(2026, 11, 18), date(2026, 12, 3), "PO/26-27/0098",
        [
            Line("TP-Link TL-SG1024D 24-Port Gigabit Switch", 2, D("7449.50"), "85176290", serials=["TPL24D7001", "TPL24D7002"], warranty="3 Years warranty"),
            Line("Netgear GS308 8-Port Gigabit Switch", 3, D("1850.25"), "85176290", serials=["NGR308A01", "NGR308A02", "NGR308A03"], warranty="1 Year warranty"),
        ],
        tax="inter", date_fmt="%Y-%m-%d", round_off=True, payment_terms="Net 15 days",
        labels={"invoice_no": "Tax Invoice No.", "date": "Invoice Date", "due": "Due On", "po": "PO Reference"},
    ),
    Spec(
        "inv_e_scan_clean", "scanned image only (clean scan), CGST + SGST, needs OCR", BRINDLE, LOTUS, LOTUS,
        "BDC-2611-0555", date(2026, 11, 21), date(2026, 12, 5), "LSS-PO-7712",
        [
            laptop("Lenovo IdeaPad Slim 3 Laptop, Intel Core i3-1215U, 8 GB RAM, 256 GB SSD", 1, "33500", ["PFE5SCAN01"], "1 Year warranty"),
            Line("Zebronics Wired Keyboard", 2, D("450"), "84716090"),
        ],
        date_fmt="%d.%m.%Y", payment_terms="Net 15 days",
        labels={"invoice_no": "Bill No", "date": "Date", "due": "Due Date", "po": "P.O. Number"},
    ),
    Spec(
        "inv_f_scan_degraded", "scanned image only, low resolution, blurred, skewed, JPEG damage, IGST", OMBRIX, ORCHID, None,
        "OSE/26-27/1244", date(2026, 11, 9), date(2026, 11, 24), "PO-77/2026",
        [
            laptop("Acer Aspire 5 Laptop, Intel Core i5-1235U, 16 GB RAM, 512 GB SSD", 1, "52000", ["NXTESTF001"], "1 Year warranty"),
            Line("Samsung LS27 27 inch Monitor", 1, D("14750"), "852852", serials=["SMTESTF002"], warranty="3 Years warranty"),
        ],
        tax="inter", date_fmt="%d-%b-%Y", payment_terms="Net 15 days",
        labels={"invoice_no": "Invoice #", "date": "Date", "due": "Due Date", "po": "Purchase Order No."},
    ),
    Spec(
        "inv_g_total_mismatch", "text, deliberately inconsistent: the grand total and one tax amount are wrong", KESTRELON, ORCHID, ORCHID,
        "INV-2026-0107", date(2026, 11, 16), date(2026, 12, 1), "PO-2026-1203",
        [
            Line("Dell P2422H 24 inch Monitor", 5, D("10000"), "85285200", serials=["CNKB3001", "CNKB3002", "CNKB3003", "CNKB3004", "CNKB3005"], warranty="3 Years warranty"),
        ],
        labels={"invoice_no": "Invoice No", "date": "Invoice Date", "due": "Due Date", "po": "PO No"},
        override={"grand": D("59500.00"), "cgst": D("4800.00")},
    ),
    Spec(
        "inv_h_no_invoice_number", "text, the invoice number is missing from the page", KESTRELON, ORCHID, None,
        None, date(2026, 11, 17), date(2026, 12, 2), "PO-2026-1210",
        [Line("Logitech M221 Wireless Mouse", 10, D("600"), "84716060")],
        labels={"date": "Invoice Date", "due": "Due Date", "po": "PO No"},
    ),
    Spec(
        "inv_j_usd_no_tax", "text, US dollars, no GST", QUILLON, AMBER, None,
        "Q-8841", date(2026, 11, 18), date(2026, 12, 18), "US-PO-5521",
        [
            Line("Logitech Brio 4K Webcam", 5, D("180"), serials=["LGTESTJ001", "LGTESTJ002", "LGTESTJ003", "LGTESTJ004", "LGTESTJ005"], warranty="2 Years warranty"),
            Line("Jabra Evolve2 65 Headset", 5, D("230"), serials=["JBTESTJ001", "JBTESTJ002", "JBTESTJ003", "JBTESTJ004", "JBTESTJ005"], warranty="2 Years warranty"),
        ],
        tax="none", currency="USD", date_fmt="%b %d, %Y", payment_terms="Net 30",
        labels={"invoice_no": "Invoice Number", "date": "Invoice Date", "due": "Due Date", "po": "PO #"},
    ),
]
SPEC_BY_KEY = {s.key: s for s in SPECS}

# A rupee sign needs a font that has it. Arial does; the base fonts do not.
RUPEE_FONT = None
for candidate in ("C:/Windows/Fonts/arial.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
    if Path(candidate).exists():
        pdfmetrics.registerFont(TTFont("Rupee", candidate))
        RUPEE_FONT = "Rupee"
        break


# -------------------------------------------------------------------------------------------- the drawing
class Sheet:
    def __init__(self, buf: io.BytesIO, scale: float = 1.0):
        self.c = canvas.Canvas(buf, pagesize=A4, invariant=1, pageCompression=0)
        self.c.setTitle("Synthetic test invoice")
        self.c.setAuthor("Synthetic test corpus")
        self.scale = scale

    def t(self, x, y, text, size=9, bold=False, align="l", font=None, gray=0.0):
        c = self.c
        c.setFillGray(gray)
        c.setFont(font or ("Helvetica-Bold" if bold else "Helvetica"), size * self.scale)
        {"l": c.drawString, "r": c.drawRightString, "c": c.drawCentredString}[align](x, y, text)

    def line(self, x1, y1, x2, y2, w=0.5):
        self.c.setLineWidth(w)
        self.c.setStrokeGray(0.3)
        self.c.line(x1, y1, x2, y2)

    def box(self, x, y, w, h):
        self.c.setLineWidth(0.5)
        self.c.setStrokeGray(0.3)
        self.c.rect(x, y, w, h)

    def footer(self):
        self.t(40, 40, "This is a computer generated invoice and does not require a signature.", 7.5)
        self.t(40, 29, SYNTHETIC, 7, gray=0.45)


def party_block(sh: Sheet, x, y, title, p: Party, size=9, with_contact=False):
    sh.t(x, y, title, 8, bold=True, gray=0.35)
    y -= 12
    sh.t(x, y, p.name, size + 1, bold=True)
    for ln in p.lines:
        y -= 11
        sh.t(x, y, ln, size)
    if p.gstin:
        y -= 11
        sh.t(x, y, f"GSTIN: {p.gstin}", size)
    if with_contact and p.email:
        y -= 11
        sh.t(x, y, f"Email: {p.email}  Phone: {p.phone}", size - 1)
    return y


def amount_in_words(s: Spec) -> str:
    return "Amount in words: (synthetic) " + inr(s.grand) + " only" if s.currency == "INR" else ""


def totals_rows(s: Spec, names: dict) -> list[tuple[str, str, bool]]:
    """(label, value, bold) for the totals block, in the order a vendor prints them."""
    rows: list[tuple[str, str, bool]] = []
    ov = s.override
    half = s.gst_rate / 2
    rows.append((names.get("gross", "Sub Total"), s.money(s.gross), False))
    if s.discount:
        rows.append((names.get("discount", "Discount"), s.money(s.discount), False))
    if s.tax != "none" or s.discount:
        rows.append((names.get("taxable", "Taxable Amount"), s.money(s.taxable), False))
    if s.tax == "intra":
        pct = f"{half.normalize():f}%"
        rows.append((names.get("cgst", "CGST {p}").format(p=pct), s.money(ov.get("cgst", s.cgst)), False))
        rows.append((names.get("sgst", "SGST {p}").format(p=pct), s.money(s.sgst), False))
    elif s.tax == "inter":
        rows.append((names.get("igst", "IGST {p}").format(p=f"{s.gst_rate.normalize():f}%"), s.money(s.igst), False))
    if s.tax != "none":
        rows.append((names.get("tax", "Total Tax"), s.money(s.tax_total), False))
    if s.round_off:
        rows.append(("Round Off", ("+" if s.round_amount >= 0 else "-") + s.fmt(abs(s.round_amount)), False))
    rows.append((names.get("grand", "Grand Total"), s.money(ov.get("grand", s.grand)), True))
    return rows


def wrap(text: str, width: int) -> list[str]:
    return textwrap.wrap(text, width) or [""]


def bank_lines(s: Spec) -> list[str]:
    if s.currency != "INR":
        return [f"Remit to: {s.vendor.name}", "Account (placeholder): 000000000000", "Routing (placeholder): 000000000"]
    return [
        f"Account name: {s.vendor.name}",
        "Bank: Sample Test Bank, Specimen Branch",
        "A/c No: 000000000000 (placeholder)",
        "IFSC: TEST0000001 (placeholder)",
    ]


def draw_flow(s: Spec, scale: float = 1.0) -> bytes:
    """Letterhead on the left, invoice details on the right, one table, totals under it."""
    buf = io.BytesIO()
    sh = Sheet(buf, scale)
    L = s.labels
    y = 800
    sh.t(40, y, s.vendor.name, 14, bold=True)
    for ln in s.vendor.lines:
        y -= 12
        sh.t(40, y, ln, 9)
    if s.vendor.gstin:
        y -= 12
        sh.t(40, y, f"GSTIN: {s.vendor.gstin}", 9)
    y -= 12
    sh.t(40, y, f"Email: {s.vendor.email}   Phone: {s.vendor.phone}", 8)
    sh.t(555, 800, "TAX INVOICE" if s.tax != "none" else "INVOICE", 16, bold=True, align="r")
    ry = 776
    meta = []
    if s.invoice_no:
        meta.append((L.get("invoice_no", "Invoice No"), s.invoice_no))
    meta.append((L.get("date", "Invoice Date"), s.dt(s.invoice_date)))
    if s.due_date:
        meta.append((L.get("due", "Due Date"), s.dt(s.due_date)))
    if s.po_number:
        meta.append((L.get("po", "PO No"), s.po_number))
    for label, value in meta:
        sh.t(380, ry, f"{label}: {value}", 9)
        ry -= 12
    sh.t(380, ry, f"Payment Terms: {s.payment_terms}", 9)
    sh.line(40, 722, 555, 722)
    party_block(sh, 40, 708, "BILL TO", s.customer)
    party_block(sh, 300, 708, "SHIP TO", s.ship_to or s.customer)

    # the item table
    top = 636
    heads = [("#", 44, "l"), ("Description", 62, "l"), ("HSN/SAC", 345, "l"), ("Qty", 420, "r"), ("Rate", 485, "r"), ("Amount", 553, "r")]
    sh.box(40, top - 4, 515, 16)
    for name, x, al in heads:
        sh.t(x, top, name, 8.5, bold=True, align=al)
    y = top - 18
    for n, ln in enumerate(s.lines, 1):
        sh.t(44, y, str(n), 9)
        for i, part in enumerate(wrap(ln.desc, 56)):
            sh.t(62, y - 11 * i, part, 9)
        sh.t(345, y, ln.hsn, 9)
        sh.t(420, y, f"{ln.qty} Nos", 9, align="r")
        sh.t(485, y, s.fmt(ln.rate), 9, align="r")
        sh.t(553, y, s.fmt(ln.gross), 9, align="r")
        y -= 11 * len(wrap(ln.desc, 56))
        if ln.disc_pct:
            sh.t(62, y, f"Discount {ln.disc_pct.normalize():f}%: -{s.fmt(ln.discount)}", 8)
            y -= 11
        if ln.serials:
            sh.t(62, y, "Serial Numbers: " + ", ".join(ln.serials), 8.5)
            y -= 11
        if ln.warranty:
            sh.t(62, y, ln.warranty, 8.5)
            y -= 11
        y -= 5
        sh.line(40, y + 8, 555, y + 8, 0.3)
    # totals
    y -= 14
    for label, value, bold in totals_rows(s, {}):
        sh.t(400, y, label, 9, bold=bold)
        sh.t(553, y, value, 9, bold=bold, align="r")
        y -= 13
    y -= 6
    words = amount_in_words(s)
    if words:
        sh.t(40, y, words, 8.5)
        y -= 14
    sh.t(40, y, f"Payment terms: {s.payment_terms}", 9)
    y -= 14
    sh.t(40, y, "Bank details", 9, bold=True)
    for ln in bank_lines(s):
        y -= 11
        sh.t(40, y, ln, 8.5)
    sh.footer()
    sh.c.showPage()
    sh.c.save()
    return buf.getvalue()


def draw_sidepanel(s: Spec, scale: float = 1.0) -> bytes:
    """Vendor top-right, invoice details in a left panel, customer below the vendor, table in the middle, totals bottom-right.
    The page is drawn out of reading order (totals first, vendor last) the way some report tools write it."""
    buf = io.BytesIO()
    sh = Sheet(buf, scale)
    L = s.labels
    # 1) totals, bottom right
    names = {"gross": "Items Total", "discount": "Total Discount", "taxable": "Taxable Value", "cgst": "CGST ({p})", "sgst": "SGST ({p})", "igst": "IGST ({p})", "tax": "Total GST", "grand": "Total Amount Payable"}
    y = 300
    sh.box(330, 150, 225, 168)
    for label, value, bold in totals_rows(s, names):
        sh.t(338, y, label, 9, bold=bold)
        sh.t(548, y, value, 9, bold=bold, align="r")
        y -= 14
    # 2) bank and terms, bottom left
    y = 300
    sh.t(40, y, "Payment details", 9, bold=True)
    for ln in bank_lines(s):
        y -= 11
        sh.t(40, y, ln, 8.5)
    y -= 16
    sh.t(40, y, f"Terms: {s.payment_terms}", 8.5)
    # 3) the table, written column by column
    top = 590
    cols = [("Description", 62, "l"), ("Qty", 395, "r"), ("Rate", 450, "r"), ("Disc", 485, "r"), ("Amount", 553, "r")]
    sh.box(40, top - 4, 515, 16)
    rows_y = []
    y = top - 18
    for ln in s.lines:
        rows_y.append(y)
        y -= 11 * len(wrap(ln.desc, 52)) + (11 if ln.serials else 0) + (11 if ln.warranty else 0) + 8
    for name, x, al in cols:
        sh.t(x, top, name, 8.5, bold=True, align=al)
        for ln, ry in zip(s.lines, rows_y):
            if name == "Description":
                yy = ry
                for part in wrap(ln.desc, 52):
                    sh.t(x, yy, part, 9)
                    yy -= 11
                if ln.serials:
                    sh.t(x, yy, "Serial No: " + ", ".join(ln.serials), 8.5)
                    yy -= 11
                if ln.warranty:
                    sh.t(x, yy, f"Warranty: {ln.warranty}", 8.5)
            elif name == "Qty":
                sh.t(x, ry, str(ln.qty), 9, align=al)
            elif name == "Rate":
                sh.t(x, ry, s.fmt(ln.rate), 9, align=al)
            elif name == "Disc":
                sh.t(x, ry, (f"{ln.disc_pct.normalize():f}%" if ln.disc_pct else "-"), 9, align=al)
            else:
                sh.t(x, ry, s.fmt(ln.taxable), 9, align=al)
    # 4) customer, below the vendor
    party_block(sh, 330, 700, "BILLED TO", s.customer)
    # 5) invoice details panel, left
    sh.box(40, 640, 150, 160)
    sh.t(48, 786, "INVOICE DETAILS", 8.5, bold=True)
    py = 770
    items = []
    if s.invoice_no:
        items.append((L.get("invoice_no", "Invoice #"), s.invoice_no))
    items.append((L.get("date", "Date"), s.dt(s.invoice_date)))
    if s.due_date:
        items.append((L.get("due", "Due Date"), s.dt(s.due_date)))
    if s.po_number:
        items.append((L.get("po", "Purchase Order No."), s.po_number))
    for label, value in items:
        sh.t(48, py, label, 7.5, gray=0.35)
        sh.t(48, py - 11, value, 9.5, bold=True)
        py -= 28
    # 6) the vendor, last, top right
    sh.t(555, 800, s.vendor.name, 14, bold=True, align="r")
    vy = 786
    for ln in s.vendor.lines:
        sh.t(555, vy, ln, 9, align="r")
        vy -= 11
    if s.vendor.gstin:
        sh.t(555, vy, f"GSTIN: {s.vendor.gstin}", 9, align="r")
        vy -= 11
    sh.t(555, vy, f"{s.vendor.email}  |  {s.vendor.phone}", 8, align="r")
    sh.footer()
    sh.c.showPage()
    sh.c.save()
    return buf.getvalue()


def state_of(p: Party) -> str:
    last = p.lines[-1]
    return last.split(",")[1].rsplit(" ", 1)[0].strip() if "," in last else ""


def draw_gst_table(s: Spec, scale: float = 1.0) -> bytes:
    """The classic Indian GST layout: header box, party boxes, a wide table with taxable value and tax per line
    (rate and amount in their own columns), a tax summary and the amount in words."""
    buf = io.BytesIO()
    sh = Sheet(buf, scale)
    L = s.labels
    rupee = RUPEE_FONT if s.currency == "INR" else None
    sign = "₹"
    sh.box(30, 735, 535, 85)
    sh.t(298, 805, "TAX INVOICE", 13, bold=True, align="c")
    sh.t(38, 790, s.vendor.name, 12, bold=True)
    for i, ln in enumerate(s.vendor.lines):
        sh.t(38, 777 - 11 * i, ln, 9)
    sh.t(38, 755, f"GSTIN: {s.vendor.gstin}   Email: {s.vendor.email}", 8.5)
    sh.t(38, 744, f"Phone: {s.vendor.phone}", 8.5)
    sh.t(330, 790, f"{L.get('invoice_no', 'Invoice No')}: {s.invoice_no}", 9)
    sh.t(330, 778, f"{L.get('date', 'Invoice Date')}: {s.dt(s.invoice_date)}", 9)
    if s.due_date:
        sh.t(330, 766, f"{L.get('due', 'Due Date')}: {s.dt(s.due_date)}", 9)
    if s.po_number:
        sh.t(330, 754, f"{L.get('po', 'PO No')}: {s.po_number}", 9)
    sh.t(330, 742, f"Place of supply: {state_of(s.customer)}", 8.5)
    sh.box(30, 650, 265, 80)
    party_block(sh, 38, 722, "BILL TO", s.customer)
    sh.box(295, 650, 270, 80)
    party_block(sh, 303, 722, "SHIP TO", s.ship_to or s.customer)
    # the table: (header lines, right edge)
    inter = s.tax == "inter"
    if not inter:
        cols = [(("HSN/SAC", ""), 232), (("Qty", ""), 262), (("Rate", ""), 312), (("Taxable", "Value"), 366), (("CGST", "Rate"), 392),
                (("CGST", "Amount"), 435), (("SGST", "Rate"), 462), (("SGST", "Amount"), 506), (("Line", "Total"), 562)]
        wrap_at = 28
    else:
        cols = [(("HSN/SAC", ""), 252), (("Qty", ""), 292), (("Rate", ""), 352), (("Taxable", "Value"), 420), (("IGST", "Rate"), 458),
                (("IGST", "Amount"), 515), (("Line", "Total"), 562)]
        wrap_at = 34
    top = 628
    sh.box(30, top - 12, 535, 28)
    sh.t(32, top, "#", 8, bold=True)
    sh.t(46, top, "Description of goods", 8, bold=True)
    for (h1, h2), edge in cols:
        sh.t(edge, top, h1, 7.5, bold=True, align="r")
        if h2:
            sh.t(edge, top - 9, h2, 7.5, bold=True, align="r")
    y = top - 26
    half = s.gst_rate / 2
    for n, ln in enumerate(s.lines, 1):
        cg, sg, ig = s.line_tax(ln)
        sh.t(32, y, str(n), 8.5)
        parts = wrap(ln.desc, wrap_at)
        for i, part in enumerate(parts):
            sh.t(46, y - 10 * i, part, 8)
        if not inter:
            cells = [ln.hsn, f"{ln.qty} Nos", s.fmt(ln.rate), s.fmt(ln.taxable), f"{half.normalize():f}%", s.fmt(cg), f"{half.normalize():f}%", s.fmt(sg), s.fmt(ln.taxable + cg + sg)]
        else:
            cells = [ln.hsn, f"{ln.qty} Nos", s.fmt(ln.rate), s.fmt(ln.taxable), f"{s.gst_rate.normalize():f}%", s.fmt(ig), s.fmt(ln.taxable + ig)]
        for ((_, _), edge), cell in zip(cols, cells):
            sh.t(edge, y, cell, 8, align="r")
        y -= 10 * len(parts)
        if ln.serials:
            sh.t(46, y, "Serial No: " + ", ".join(ln.serials), 7.5)
            y -= 10
        if ln.warranty:
            sh.t(46, y, ln.warranty, 7.5)
            y -= 10
        y -= 5
        sh.line(30, y + 8, 565, y + 8, 0.3)
    # the tax summary, right
    y -= 12
    sh.t(300, y, "Tax summary", 9, bold=True)
    y -= 14
    rows = totals_rows(s, {"gross": "Sub Total", "taxable": "Total Taxable Value", "cgst": "CGST @ {p}", "sgst": "SGST @ {p}", "igst": "IGST @ {p}", "tax": "Total Tax Amount", "grand": "Grand Total"})
    for label, value, bold in rows:
        sh.t(340, y, label, 9, bold=bold)
        if bold and rupee:
            sh.t(561, y, f"{sign} {value}", 9, bold=False, align="r", font=rupee)
        else:
            sh.t(561, y, value, 9, bold=bold, align="r")
        y -= 13
    sh.t(38, y + 6, amount_in_words(s), 8.5)
    y -= 12
    sh.t(38, y + 6, f"Payment terms: {s.payment_terms}", 9)
    for i, ln in enumerate(bank_lines(s)):
        sh.t(38, y - 8 - 11 * i, ln, 8.5)
    sh.footer()
    sh.c.showPage()
    sh.c.save()
    return buf.getvalue()


def draw_text_only_letter() -> bytes:
    """Not an invoice: an internal note. The import must say so instead of inventing invoice fields."""
    buf = io.BytesIO()
    sh = Sheet(buf)
    sh.t(40, 790, "Asset Review Committee - meeting note (synthetic)", 13, bold=True)
    body = [
        "Attendees: facilities, finance and IT representatives (made-up names only).",
        "The committee talked about the laptop refresh plan for next year and the budget.",
        "No purchase was agreed in this meeting. Quotes will be collected before the next review.",
        "Action: IT to collect three quotes. Finance to confirm the budget code.",
        "Next meeting in four weeks. Notes prepared for the team.",
    ]
    for i, line in enumerate(body):
        sh.t(40, 760 - 16 * i, line, 10)
    sh.footer()
    sh.c.showPage()
    sh.c.save()
    return buf.getvalue()


LAYOUT = {
    "inv_a_text_standard": draw_flow,
    "inv_b_text_sidepanel": draw_sidepanel,
    "inv_c_gst_cgst_sgst": draw_gst_table,
    "inv_d_gst_igst": draw_gst_table,
    "inv_g_total_mismatch": draw_flow,
    "inv_h_no_invoice_number": draw_flow,
    "inv_j_usd_no_tax": draw_flow,
}


# ----------------------------------------------------------------------------------------------- the scans
def render_page(pdf: bytes, dpi: int):
    import pypdfium2 as pdfium

    return pdfium.PdfDocument(pdf)[0].render(scale=dpi / 72).to_pil().convert("RGB")


def scan_pdf(image, dpi: int, quality: int) -> bytes:
    out = io.BytesIO()
    image.save(out, format="PDF", resolution=dpi, quality=quality)
    return out.getvalue()


def make_clean_scan(source: bytes) -> bytes:
    """A flatbed scan: 200 dpi, a trace of paper tone and speckle, a very small tilt. Readable by eye and by OCR."""
    import numpy as np
    from PIL import Image

    rng = random.Random(11)
    img = render_page(source, 200).convert("L")
    img = img.rotate(0.35, resample=Image.Resampling.BICUBIC, fillcolor=255, expand=False)
    arr = np.asarray(img, dtype="float32")
    arr = arr * 0.96 + 6
    noise = np.random.default_rng(11).normal(0, 3.0, arr.shape)
    arr = np.clip(arr + noise, 0, 255)
    for _ in range(120):  # a few specks
        x, y = rng.randrange(arr.shape[1] - 2), rng.randrange(arr.shape[0] - 2)
        arr[y : y + 2, x : x + 2] = rng.randrange(60, 140)
    return scan_pdf(Image.fromarray(arr.astype("uint8")).convert("RGB"), 200, 80)


def make_degraded_scan(source: bytes) -> bytes:
    """A poor scan: 100 dpi, soft focus, skewed about 1.4 degrees, uneven light, hard JPEG compression."""
    import numpy as np
    from PIL import Image, ImageFilter

    img = render_page(source, 100).convert("L")
    img = img.filter(ImageFilter.GaussianBlur(0.9))
    img = img.rotate(-1.4, resample=Image.Resampling.BILINEAR, fillcolor=255, expand=False)
    arr = np.asarray(img, dtype="float32")
    h, w = arr.shape
    shade = np.linspace(1.0, 0.82, w)[None, :] * np.linspace(0.97, 1.0, h)[:, None]  # darker towards one edge
    arr = 255 - (255 - arr) * 0.82  # washed-out ink
    arr = arr * shade + np.random.default_rng(23).normal(0, 7.0, arr.shape)
    return scan_pdf(Image.fromarray(np.clip(arr, 0, 255).astype("uint8")).convert("RGB"), 100, 22)


# ---------------------------------------------------------------------------------------------- the files
def expected(s: Spec) -> dict:
    def d(v):
        return None if v is None else f"{q(v):.2f}"

    vendor_lines = [ln for ln in s.lines if ln.asset]
    return {
        "kind": s.kind,
        "vendor_name": s.vendor.name,
        "vendor_gstin": s.vendor.gstin,
        "customer_name": s.customer.name,
        "customer_gstin": s.customer.gstin,
        "invoice_no": s.invoice_no,
        "invoice_date": s.invoice_date.isoformat(),
        "due_date": s.due_date.isoformat() if s.due_date else None,
        "po_number": s.po_number,
        "currency": s.currency,
        "taxable": d(s.taxable),
        "discount": d(s.discount) if s.discount else None,
        "cgst": d(s.override.get("cgst", s.cgst)) if s.tax == "intra" else None,
        "sgst": d(s.sgst) if s.tax == "intra" else None,
        "igst": d(s.igst) if s.tax == "inter" else None,
        "tax_total": d(s.tax_total) if s.tax != "none" else None,
        "grand_total": d(s.override.get("grand", s.grand)),
        "units": sum(ln.qty for ln in vendor_lines),
        "serials": [sn for ln in vendor_lines for sn in ln.serials],
        "lines": [
            {
                "description_starts": ln.desc.split(",")[0],
                "quantity": ln.qty,
                "unit_price": d(ln.rate),
                "amount": d(ln.taxable),
                "discount_pct": f"{ln.disc_pct.normalize():f}" if ln.disc_pct else None,
                # the side-panel layout has no HSN column, so it prints none
                "hsn": None if LAYOUT.get(s.key) is draw_sidepanel else (ln.hsn or None),
            }
            for ln in vendor_lines
        ],
    }


def build() -> dict[str, bytes]:
    files: dict[str, bytes] = {}
    for s in SPECS:
        if s.key in LAYOUT:
            files[s.key + ".pdf"] = LAYOUT[s.key](s)
    # the two scans are pictures of invoices that are drawn only for this purpose
    files["inv_e_scan_clean.pdf"] = make_clean_scan(draw_flow(SPEC_BY_KEY["inv_e_scan_clean"], 1.12))
    files["inv_f_scan_degraded.pdf"] = make_degraded_scan(draw_sidepanel(SPEC_BY_KEY["inv_f_scan_degraded"], 1.05))
    files["inv_i_not_an_invoice.pdf"] = draw_text_only_letter()
    return files


def main() -> None:
    files = build()
    manifest = {"note": SYNTHETIC, "invoices": {}}
    for s in SPECS:
        manifest["invoices"][s.key + ".pdf"] = expected(s)
    manifest["invoices"]["inv_i_not_an_invoice.pdf"] = {"kind": "text, not an invoice (a meeting note)"}
    for name, data in files.items():
        (HERE / name).write_bytes(data)
    (HERE / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print("wrote", len(files), "PDFs and manifest.json to", HERE)


if __name__ == "__main__":
    main()
