"""Invoice PDF to asset (plan item 6), with invoices generated as real PDFs."""

from __future__ import annotations

import io
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
from sqlalchemy.orm import Session

from app.models.asset import Asset, AssetType
from app.models.audit_log import AuditLog
from app.models.vendor import Vendor
from tests.fixtures.users import _login_headers

INVOICE_LINES = [
    "Quick Systems Pvt Ltd",
    "GSTIN: 27AAAAA0000A1Z5",
    "TAX INVOICE",
    "Invoice No: QS/2026/0451",
    "Invoice Date: {date}",
    "PO No: PO-7788",
    "1 Dell Latitude 5450 Laptop i7-1365U 16 GB RAM 512 GB SSD 2 Nos 78,500.00 1,57,000.00",
    "Serial Numbers: {serials}",
    "3 Years on-site warranty",
    "Sub Total: 1,57,000.00",
    "CGST 9%: 14,130.00",
    "SGST 9%: 14,130.00",
    "Grand Total: 1,85,260.00",
]


def make_pdf(lines: list[str]) -> bytes:
    buf = io.BytesIO()
    page = canvas.Canvas(buf, pagesize=A4)
    y = 800
    for line in lines:
        page.drawString(40, y, line)
        y -= 18
    page.save()
    return buf.getvalue()


def invoice_pdf(*, serials: str = "SNLAT001, SNLAT002", when: date | None = None, number: str | None = None) -> bytes:
    text = [ln.format(date=(when or date.today() - timedelta(days=3)).strftime("%d/%m/%Y"), serials=serials) for ln in INVOICE_LINES]
    if number:
        text[3] = f"Invoice No: {number}"
    return make_pdf(text)


def blank_pdf() -> bytes:
    buf = io.BytesIO()
    page = canvas.Canvas(buf, pagesize=A4)
    page.rect(40, 40, 200, 200)  # a "scan": no text at all
    page.save()
    return buf.getvalue()


@pytest.fixture
def laptop_type(db: Session) -> AssetType:
    row = AssetType(code="LAPTOP", name="Laptop", is_active=True)
    db.add(row)
    db.commit()
    return row


def _upload(client: TestClient, headers: dict, data: bytes, name: str = "invoice.pdf"):
    return client.post("/api/invoice-imports", headers=headers, files={"file": (name, io.BytesIO(data), "application/pdf")})


@pytest.mark.integration
def test_upload_reads_the_invoice_into_one_row_per_unit(
    client: TestClient, auth_headers: dict, vendor_a: Vendor, laptop_type: AssetType, db: Session
):
    response = _upload(client, auth_headers, invoice_pdf())
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["status"] == "READY_FOR_REVIEW"
    assert body["reference_no"] == f"AM-INV-{body['id']:05d}"
    assert (body["invoice_no"], body["po_number"], body["vendor_id"]) == ("QS/2026/0451", "PO-7788", vendor_a.id)
    assert body["grand_total"] == "185260.00"
    assert [i["serial_number"] for i in body["items"]] == ["SNLAT001", "SNLAT002"]
    item = body["items"][0]
    assert (item["brand"], item["model"], item["asset_type_id"]) == ("Dell", "Latitude 5450", laptop_type.id)
    assert (item["unit_price"], item["warranty_months"], item["ram"]) == ("78500.00", 36, "16 GB")
    assert body["can_approve"] is True, body["issues"]
    # Nothing exists yet: approval is a person's decision.
    assert db.query(Asset).filter(Asset.serial_number.in_(["SNLAT001", "SNLAT002"])).count() == 0


@pytest.mark.integration
def test_approval_creates_the_assets_once_and_records_who(
    client: TestClient, auth_headers: dict, vendor_a: Vendor, laptop_type: AssetType, db: Session
):
    body = _upload(client, auth_headers, invoice_pdf()).json()
    approved = client.post(f"/api/invoice-imports/{body['id']}/approve", headers=auth_headers)
    assert approved.status_code == 200, approved.text
    result = approved.json()
    assert result["status"] == "ASSETS_CREATED"
    assert result["approved_by"] == "Admin User"
    assets = db.query(Asset).filter(Asset.serial_number.in_(["SNLAT001", "SNLAT002"])).order_by(Asset.serial_number).all()
    assert len(assets) == 2
    assert all(a.vendor_id == vendor_a.id and a.status == "AVAILABLE" for a in assets)
    assert str(assets[0].purchase_cost) == "78500.00"
    assert assets[0].warranty_expiry_date is not None
    assert [i["asset_id"] for i in result["items"]] == [a.id for a in assets]
    audit = db.query(AuditLog).filter(AuditLog.action == "INVOICE_APPROVED").one()
    assert audit.details["assets"] == [a.asset_code for a in sorted(assets, key=lambda a: a.id)]

    again = client.post(f"/api/invoice-imports/{body['id']}/approve", headers=auth_headers)
    assert again.status_code == 400
    assert db.query(Asset).filter(Asset.serial_number.in_(["SNLAT001", "SNLAT002"])).count() == 2


@pytest.mark.integration
def test_same_file_and_same_invoice_number_are_caught(
    client: TestClient, auth_headers: dict, vendor_a: Vendor, laptop_type: AssetType
):
    pdf = invoice_pdf()
    first = _upload(client, auth_headers, pdf).json()
    same_file = _upload(client, auth_headers, pdf).json()
    assert same_file["status"] == "DUPLICATE"
    assert same_file["can_approve"] is False
    client.post(f"/api/invoice-imports/{first['id']}/approve", headers=auth_headers)
    renamed = _upload(client, auth_headers, invoice_pdf(serials="SNLAT009, SNLAT010", when=date.today() - timedelta(days=2))).json()
    messages = [i["message"] for i in renamed["issues"] if i["level"] == "error"]
    assert any("already imported" in m for m in messages)
    assert client.post(f"/api/invoice-imports/{renamed['id']}/approve", headers=auth_headers).status_code == 400


@pytest.mark.integration
def test_existing_serials_missing_fields_and_future_dates_block_approval(
    client: TestClient, auth_headers: dict, vendor_a: Vendor, laptop_type: AssetType, available_asset: Asset
):
    body = _upload(
        client, auth_headers, invoice_pdf(serials=f"{available_asset.serial_number}, SNNEW777", when=date.today() + timedelta(days=5))
    ).json()
    errors = {i["message"] for i in body["issues"] if i["level"] == "error"}
    assert any("already belongs to an asset" in m for m in errors)
    assert "Invoice date is in the future." in errors
    assert body["can_approve"] is False
    refused = client.post(f"/api/invoice-imports/{body['id']}/approve", headers=auth_headers)
    assert refused.status_code == 400


@pytest.mark.integration
def test_reviewer_corrections_are_kept_and_re_validated(
    client: TestClient, auth_headers: dict, vendor_a: Vendor, laptop_type: AssetType, db: Session
):
    body = _upload(client, auth_headers, invoice_pdf(serials="SNLAT001")).json()
    assert len(body["items"]) == 2 and body["items"][1]["serial_number"] is None
    missing = [i for i in body["issues"] if i["field"] == "serial_number"]
    assert missing and body["can_approve"] is False
    items = body["items"]
    items[1]["serial_number"] = "SNLAT099"
    items[0]["model"] = "Latitude 5450 (corrected)"
    fixed = client.put(f"/api/invoice-imports/{body['id']}", headers=auth_headers, json={"items": items})
    assert fixed.status_code == 200, fixed.text
    assert fixed.json()["can_approve"] is True
    assert fixed.json()["extracted"]["serials"] == ["SNLAT001"]  # the original reading is kept
    client.post(f"/api/invoice-imports/{body['id']}/approve", headers=auth_headers)
    asset = db.query(Asset).filter(Asset.serial_number == "SNLAT001").one()
    assert asset.model == "Latitude 5450 (corrected)"


@pytest.mark.integration
def test_scanned_invoice_needs_manual_entry_and_can_be_rejected(client: TestClient, auth_headers: dict):
    body = _upload(client, auth_headers, blank_pdf()).json()
    assert body["status"] == "NEEDS_MANUAL"
    assert "scanned" in body["error"]
    assert client.post(f"/api/invoice-imports/{body['id']}/reject", headers=auth_headers, json={"reason": "x"}).status_code == 422
    rejected = client.post(f"/api/invoice-imports/{body['id']}/reject", headers=auth_headers, json={"reason": "Wrong vendor"})
    assert rejected.json()["status"] == "REJECTED"


@pytest.mark.integration
def test_only_pdfs_are_accepted_and_the_original_is_kept(client: TestClient, auth_headers: dict, vendor_a: Vendor):
    not_pdf = _upload(client, auth_headers, b"hello", name="invoice.pdf")
    assert not_pdf.status_code == 400
    pdf = invoice_pdf()
    body = _upload(client, auth_headers, pdf).json()
    original = client.get(f"/api/invoice-imports/{body['id']}/file", headers=auth_headers)
    assert original.status_code == 200
    assert original.content == pdf


@pytest.mark.integration
def test_access_needs_the_invoices_module(client: TestClient, user_with_permissions, auth_headers: dict, vendor_a: Vendor):
    body = _upload(client, auth_headers, invoice_pdf()).json()
    user_with_permissions(email="reader@test.com", permissions={"invoices": "read"})
    reader = _login_headers(client, "reader@test.com", "UserPass123!")
    assert client.get(f"/api/invoice-imports/{body['id']}", headers=reader).status_code == 200
    assert client.post(f"/api/invoice-imports/{body['id']}/approve", headers=reader).status_code == 403
    assert _upload(client, reader, invoice_pdf(number="X-1")).status_code == 403
    user_with_permissions(email="none@test.com", permissions={"assets": "write"})
    other = _login_headers(client, "none@test.com", "UserPass123!")
    assert client.get("/api/invoice-imports", headers=other).status_code == 403
    assert client.get(f"/api/files/{body['file_id']}", headers=other).status_code == 403


@pytest.mark.integration
def test_requirement_form_downloads_as_a_pdf(client: TestClient, auth_headers: dict):
    response = client.get("/api/invoice-imports/requirement-form", headers=auth_headers)
    assert response.status_code == 200
    assert response.content.startswith(b"%PDF")
