"""Add asset: a bill (PDF, scanned PDF or photo) fills the form's fields. Nothing is saved."""

from __future__ import annotations

import io

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy.orm import Session

from app.models.asset import Asset, AssetType
from app.models.vendor import Vendor
from tests.fixtures.users import _login_headers
from tests.integration.test_invoice_import import invoice_pdf

URL = "/api/invoice-imports/autofill"


def _image_of(pdf: bytes, fmt: str = "PNG") -> bytes:
    import pypdfium2 as pdfium

    page = pdfium.PdfDocument(pdf)[0]
    buf = io.BytesIO()
    page.render(scale=2.6).to_pil().convert("RGB").save(buf, format=fmt)
    return buf.getvalue()


def _scanned_pdf(pdf: bytes) -> bytes:
    """A PDF that holds only a picture of the bill, so it has no text to read."""
    image = Image.open(io.BytesIO(_image_of(pdf)))
    out = io.BytesIO()
    image.save(out, format="PDF", resolution=216)
    return out.getvalue()


@pytest.fixture
def laptop_type(db: Session) -> AssetType:
    row = AssetType(code="LAPTOP", name="Laptop", is_active=True)
    db.add(row)
    db.commit()
    return row


def _post(client: TestClient, headers: dict, data: bytes, name: str, mime: str, type_id: int | None = None):
    form = {"asset_type_id": str(type_id)} if type_id else {}
    return client.post(URL, headers=headers, files={"file": (name, data, mime)}, data=form)


@pytest.mark.integration
def test_a_digital_pdf_fills_the_form_fields(client: TestClient, auth_headers: dict, laptop_type: AssetType, db: Session):
    db.add(Vendor(vendor_code="VND-9001", name="Quick Systems Pvt Ltd", gst_number="27AAAAA0000A1Z5", status="Active"))
    db.commit()
    response = _post(client, auth_headers, invoice_pdf(), "bill.pdf", "application/pdf", laptop_type.id)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["method"] == "text"
    fields = body["fields"]
    assert fields["brand"] == "Dell"
    assert fields["model"].startswith("Latitude 5450")
    assert fields["serial_number"] == "SNLAT001"
    assert fields["purchase_cost"] == "78500.00"
    assert fields["warranty_months"] == 36
    assert fields["vendor_id"]
    assert fields["purchase_date"]
    assert body["specs"]["processor"] == "Intel Core i7"
    assert body["specs"]["generation"] == "13th Gen"
    assert body["specs"]["ram"] == "16 GB"
    assert body["specs"]["storage"] == "512 GB"
    assert body["specs"]["storage_type"] == "SSD"
    assert body["unit_count"] == 2
    assert any("2 units" in note for note in body["notes"])
    # Reading a bill saves nothing.
    assert db.query(Asset).count() == 0


@pytest.mark.integration
@pytest.mark.parametrize("kind", ["scanned_pdf", "png", "jpg"])
def test_a_scanned_bill_or_a_photo_is_read_with_ocr(client: TestClient, auth_headers: dict, laptop_type: AssetType, kind: str):
    pdf = invoice_pdf()
    if kind == "scanned_pdf":
        data, name, mime = _scanned_pdf(pdf), "scan.pdf", "application/pdf"
    elif kind == "png":
        data, name, mime = _image_of(pdf), "bill.png", "image/png"
    else:
        data, name, mime = _image_of(pdf, "JPEG"), "bill.jpg", "image/jpeg"
    response = _post(client, auth_headers, data, name, mime, laptop_type.id)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["method"] == "ocr", body
    assert body["fields"]["brand"] == "Dell"
    assert body["fields"]["serial_number"] == "SNLAT001"
    assert body["fields"]["purchase_cost"] == "78500.00"


@pytest.mark.integration
def test_unreadable_and_wrong_files_are_refused_politely(client: TestClient, auth_headers: dict):
    not_a_bill = _post(client, auth_headers, b"hello world, not a pdf or image", "a.txt", "text/plain")
    assert not_a_bill.status_code == 400
    assert "PDF or an image" in not_a_bill.json()["detail"]
    blank = io.BytesIO()
    Image.new("RGB", (400, 400), "white").save(blank, format="PNG")
    empty = _post(client, auth_headers, blank.getvalue(), "blank.png", "image/png")
    assert empty.status_code == 200
    assert empty.json()["error"]
    assert empty.json()["fields"] == {}


@pytest.mark.integration
def test_a_bill_for_another_type_gets_a_warning(client: TestClient, auth_headers: dict, db: Session):
    monitor = AssetType(code="MONITOR", name="Monitor", is_active=True)
    db.add(monitor)
    db.commit()
    body = _post(client, auth_headers, invoice_pdf(), "bill.pdf", "application/pdf", monitor.id).json()
    assert any("reads as a Laptop" in note for note in body["notes"])


@pytest.mark.integration
def test_only_people_who_can_add_assets_can_read_a_bill(client: TestClient, user_with_permissions):
    user_with_permissions(email="viewer@test.com", permissions={"assets": "read"})
    headers = _login_headers(client, "viewer@test.com", "UserPass123!")
    response = _post(client, headers, invoice_pdf(), "bill.pdf", "application/pdf")
    assert response.status_code == 403


# ----------------------------------------------------------------------------- layouts
# Bills come in many layouts. These are generated as real PDFs and, for the OCR path, drawn
# to a picture first, so the reader is checked on text and on scans.

from tests.integration import bill_samples  # noqa: E402

LAYOUTS = {
    # name: (builder, brand, model start, quantity, unit price, serial, vendor words, date)
    "gst_table": ("gst_table_invoice", "HP", "ProBook 450 G10", 1, "58900.00", "5CG4123ABC", "TECHNO", "2026-11-14"),
    "monitor": ("simple_monitor_invoice", "Dell", "P2422H", 2, "11200.00", "CN0ABC12345", "Sai Computers", "2026-11-03"),
    "plain": ("plain_lines_invoice", "Lenovo", "ThinkPad E14", 1, "62500.00", "PF3XYZ77", "Vision", "2026-11-21"),
    "mouse": ("mouse_invoice", "Logitech", "M221", 10, "650.00", None, "Gadget Hub", "2026-11-05"),
}


def _layout_pdf(name: str) -> bytes:
    return getattr(bill_samples, LAYOUTS[name][0])()


@pytest.mark.integration
@pytest.mark.parametrize("layout", list(LAYOUTS))
def test_digital_bills_in_different_layouts_are_read_correctly(client: TestClient, auth_headers: dict, layout: str):
    _, brand, model, qty, price, serial, vendor, when = LAYOUTS[layout]
    body = _post(client, auth_headers, _layout_pdf(layout), "bill.pdf", "application/pdf").json()
    fields = body["fields"]
    assert body["method"] == "text"
    assert fields["brand"] == brand
    assert fields["model"].startswith(model), fields["model"]
    assert fields["purchase_cost"] == price
    assert fields["purchase_date"] == when
    assert body["unit_count"] == qty
    assert vendor.lower() in (body["vendor_name"] or "").lower()
    if serial:
        assert fields["serial_number"] == serial
    # Rate before tax is the cost, never the line total or the grand total.
    assert fields["purchase_cost"] != "69502.00"


@pytest.mark.integration
def test_specifications_are_split_into_the_forms_fields(client: TestClient, auth_headers: dict):
    body = _post(client, auth_headers, _layout_pdf("gst_table"), "bill.pdf", "application/pdf").json()
    assert body["specs"] == {
        "processor": "Intel Core i5",
        "generation": "13th Gen",
        "ram": "16 GB",
        "storage": "512 GB",
        "storage_type": "NVMe",
    }
    assert body["fields"]["warranty_months"] == 36


@pytest.mark.integration
@pytest.mark.parametrize("layout", ["gst_table", "monitor", "plain", "mouse"])
def test_scanned_bills_in_different_layouts_are_read_with_ocr(client: TestClient, auth_headers: dict, layout: str):
    _, brand, _model, qty, price, serial, _vendor, when = LAYOUTS[layout]
    scanned = _scanned_pdf(_layout_pdf(layout))
    body = _post(client, auth_headers, scanned, "scan.pdf", "application/pdf").json()
    fields = body["fields"]
    assert body["method"] == "ocr"
    assert fields.get("brand") == brand, body
    assert fields.get("purchase_cost") == price, body
    assert fields.get("purchase_date") == when, body
    assert body["unit_count"] == qty
    if serial:
        assert fields.get("serial_number") == serial


# ---------------------------------------------------------------------- vendor form


BASE = [
    {"key": "brand", "label": "Brand", "group": "Basic details", "required": True},
    {"key": "model", "label": "Model", "group": "Basic details", "required": True},
    {"key": "serial_number", "label": "Serial number", "group": "Basic details", "required": True},
    {"key": "purchase_cost", "label": "Purchase cost", "group": "Basic details"},
    {"key": "warranty_months", "label": "Warranty period", "group": "Basic details"},
]
LAPTOP_FIELDS = BASE + [
    {"key": "processor", "label": "Processor", "group": "Laptop specifications"},
    {"key": "ram", "label": "RAM", "group": "Laptop specifications"},
    {"key": "adapter_wattage", "label": "Wattage", "group": "Adapter"},
]
CABLE_FIELDS = BASE + [
    {"key": "cable_type", "label": "Cable type", "group": "Cable specifications"},
    {"key": "length", "label": "Length", "group": "Cable specifications"},
    {"key": "connector", "label": "Connector", "group": "Cable specifications"},
]


def _format_text(client: TestClient, headers: dict, type_id: int | None, fields: list[dict]) -> str:
    from pypdf import PdfReader

    response = client.post("/api/invoice-imports/requirement-form", headers=headers, json={"asset_type_id": type_id, "fields": fields})
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/pdf"
    assert "bill-format.pdf" in response.headers["content-disposition"]
    return " ".join(page.extract_text() for page in PdfReader(io.BytesIO(response.content)).pages)


@pytest.mark.integration
def test_the_bill_format_follows_the_asset_form_of_the_chosen_type(client: TestClient, auth_headers: dict, laptop_type: AssetType, db: Session):
    cable = AssetType(code="CABLE", name="Cable", is_active=True)
    db.add(cable)
    db.commit()

    laptop = _format_text(client, auth_headers, laptop_type.id, LAPTOP_FIELDS)
    for label in ("BILL FORMAT", "Laptop", "Brand", "Serial number", "Processor", "RAM", "Adapter", "Wattage", "Invoice No", "Grand Total"):
        assert label in laptop, label
    assert "Cable type" not in laptop

    wire = _format_text(client, auth_headers, cable.id, CABLE_FIELDS)
    for label in ("Cable", "Cable type", "Length", "Connector", "Brand", "Serial number"):
        assert label in wire, label
    assert "Processor" not in wire and "Wattage" not in wire


@pytest.mark.integration
def test_bill_format_text_cannot_inject_markup(client: TestClient, auth_headers: dict):
    nasty = [{"key": "x", "label": "<b>Evil</b> & <font size=900>", "group": "<i>G</i>"}]
    text = _format_text(client, auth_headers, None, nasty)
    assert "Evil" in text and "<b>" in text


@pytest.mark.integration
def test_a_bill_written_in_the_bill_format_fills_the_types_own_fields(client: TestClient, auth_headers: dict, db: Session):
    """'Label: value' lines are read for the fields of the chosen type, wires and chargers included."""
    import json as jsonlib

    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate

    cable = AssetType(code="CABLE", name="Cable", is_active=True)
    db.add(cable)
    db.commit()
    cell = getSampleStyleSheet()["BodyText"]
    lines = [
        "Gadget Hub",
        "Invoice No: GH-900   Invoice Date: 12/11/2026",
        "Brand: Anker",
        "Model: PowerLine III",
        "Serial number: AK123456, AK123457",
        "Purchase cost: Rs. 799.00",
        "Warranty period: 18 Months",
        "Cable type: USB-C to Lightning",
        "Length: 1.8 m",
        "Connector: USB-C",
        "Grand Total: 1,598.00",
    ]
    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=A4).build([Paragraph(line, cell) for line in lines])
    response = client.post(
        URL,
        headers=auth_headers,
        files={"file": ("bill.pdf", buf.getvalue(), "application/pdf")},
        data={"asset_type_id": str(cable.id), "fields": jsonlib.dumps(CABLE_FIELDS)},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    fields = body["fields"]
    assert (fields["brand"], fields["model"]) == ("Anker", "PowerLine III")
    assert fields["serial_number"] == "AK123456"
    assert fields["purchase_cost"] == "799.00"
    assert fields["warranty_months"] == 18
    assert fields["purchase_date"] == "2026-11-12"
    assert body["specs"] == {"cable_type": "USB-C to Lightning", "length": "1.8 m", "connector": "USB-C"}
    assert body["unit_count"] == 2


@pytest.mark.integration
def test_an_invoice_written_as_the_vendor_form_asks_fills_every_field(client: TestClient, auth_headers: dict, laptop_type: AssetType):
    """The form's example line, as a real invoice, is read completely."""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Table

    styles = getSampleStyleSheet()
    cell = styles["BodyText"]
    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=A4).build(
        [
            Paragraph("<b>Quick Systems Pvt Ltd</b>", cell),
            Paragraph("GSTIN: 27AAAAA0000A1Z5", cell),
            Paragraph("Invoice No: INV/25-26/1187  Invoice Date: 14/11/2026  PO No: PO-2231", cell),
            Table(
                [
                    ["Sr", "Description of goods", "Qty", "Rate (before GST)", "Amount"],
                    [
                        "1",
                        Paragraph(
                            "Dell Latitude 5450 Laptop, Intel Core i5-1335U, 16 GB DDR4 RAM, 512 GB NVMe SSD, 3 Years Warranty",
                            cell,
                        ),
                        "2 Nos",
                        "58,900.00",
                        "1,17,800.00",
                    ],
                ]
            ),
            Paragraph("Serial No: 5CG4123ABC, 5CG4123ABD", cell),
            Paragraph("Grand Total: 1,38,404.00", cell),
        ]
    )
    body = _post(client, auth_headers, buf.getvalue(), "bill.pdf", "application/pdf", laptop_type.id).json()
    fields = body["fields"]
    assert (fields["brand"], fields["model"]) == ("Dell", "Latitude 5450")
    assert fields["serial_number"] == "5CG4123ABC"
    assert fields["purchase_cost"] == "58900.00"
    assert fields["purchase_date"] == "2026-11-14"
    assert fields["warranty_months"] == 36
    assert body["specs"] == {
        "processor": "Intel Core i5",
        "generation": "13th Gen",
        "ram": "16 GB",
        "storage": "512 GB",
        "storage_type": "NVMe",
    }
    assert body["unit_count"] == 2
