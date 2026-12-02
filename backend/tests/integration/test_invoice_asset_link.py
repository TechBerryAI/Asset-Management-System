"""An asset registered from an invoice keeps its link to that invoice (plan item 6, final QA).

Also: an asset that other records point at (an invoice, an approval request, a ticket)
is retired with Dump, not deleted, so a delete is refused with a clear message.
"""

from __future__ import annotations

import io

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.asset import Asset, AssetHistory, AssetType
from app.models.invoice import InvoiceImportItem
from app.models.vendor import Vendor
from tests.fixtures.users import _login_headers
from tests.integration.test_invoice_import import invoice_pdf, make_pdf


@pytest.fixture
def laptop_type(db: Session) -> AssetType:
    row = AssetType(code="LAPTOP", name="Laptop", is_active=True)
    db.add(row)
    db.commit()
    return row


def _register(client: TestClient, headers: dict, pdf: bytes) -> dict:
    uploaded = client.post("/api/invoice-imports", headers=headers, files={"file": ("invoice.pdf", io.BytesIO(pdf), "application/pdf")})
    assert uploaded.status_code == 201, uploaded.text
    approved = client.post(f"/api/invoice-imports/{uploaded.json()['id']}/approve", headers=headers)
    assert approved.status_code == 200, approved.text
    return approved.json()


@pytest.mark.integration
def test_asset_page_names_the_invoice_and_opens_the_original_pdf(
    client: TestClient, auth_headers: dict, vendor_a: Vendor, laptop_type: AssetType
):
    pdf = invoice_pdf(serials="SNLINK01, SNLINK02", number="QS/2026/0777")
    result = _register(client, auth_headers, pdf)

    for item in result["items"]:
        detail = client.get(f"/api/assets/{item['asset_id']}", headers=auth_headers)
        assert detail.status_code == 200, detail.text
        assert detail.json()["source_invoice"] == {
            "import_id": result["id"],
            "reference_no": result["reference_no"],
            "invoice_no": "QS/2026/0777",
            "invoice_date": result["invoice_date"],
            "vendor_name": result["vendor_name"],
        }

    source = client.get(f"/api/assets/{result['items'][0]['asset_id']}", headers=auth_headers).json()["source_invoice"]
    original = client.get(f"/api/invoice-imports/{source['import_id']}/file", headers=auth_headers)
    assert original.status_code == 200
    assert original.headers["content-type"] == "application/pdf"
    assert original.content == pdf


@pytest.mark.integration
def test_asset_added_by_hand_has_no_source_invoice(client: TestClient, auth_headers: dict, available_asset: Asset):
    detail = client.get(f"/api/assets/{available_asset.id}", headers=auth_headers)
    assert detail.status_code == 200
    assert detail.json()["source_invoice"] is None


@pytest.mark.integration
def test_rejected_invoice_is_not_shown_as_a_source(
    client: TestClient, auth_headers: dict, vendor_a: Vendor, laptop_type: AssetType, available_asset: Asset, db: Session
):
    """Only an invoice whose assets were created counts; a stray item link on a rejected import does not."""
    uploaded = client.post(
        "/api/invoice-imports",
        headers=auth_headers,
        files={"file": ("invoice.pdf", io.BytesIO(invoice_pdf(serials="SNREJ01, SNREJ02", number="QS/2026/0778")), "application/pdf")},
    ).json()
    assert client.post(f"/api/invoice-imports/{uploaded['id']}/reject", headers=auth_headers, json={"reason": "Wrong vendor"}).status_code == 200
    item = db.get(InvoiceImportItem, uploaded["items"][0]["id"])
    item.asset_id = available_asset.id
    db.commit()
    assert client.get(f"/api/assets/{available_asset.id}", headers=auth_headers).json()["source_invoice"] is None


@pytest.mark.integration
def test_asset_readers_see_the_reference_and_invoice_readers_open_the_pdf(
    client: TestClient, auth_headers: dict, user_with_permissions, vendor_a: Vendor, laptop_type: AssetType
):
    result = _register(client, auth_headers, invoice_pdf(serials="SNLINK03, SNLINK13", number="QS/2026/0779"))
    asset_id = result["items"][0]["asset_id"]

    user_with_permissions(email="assets.reader@test.com", permissions={"assets": "read"})
    assets_only = _login_headers(client, "assets.reader@test.com", "UserPass123!")
    detail = client.get(f"/api/assets/{asset_id}", headers=assets_only)
    assert detail.status_code == 200
    assert detail.json()["source_invoice"]["reference_no"] == result["reference_no"]
    # The PDF itself stays behind the Invoices permission, as before.
    assert client.get(f"/api/invoice-imports/{result['id']}/file", headers=assets_only).status_code == 403

    user_with_permissions(email="both.reader@test.com", permissions={"assets": "read", "invoices": "read"})
    both = _login_headers(client, "both.reader@test.com", "UserPass123!")
    assert client.get(f"/api/invoice-imports/{result['id']}/file", headers=both).status_code == 200


TWO_MODEL_INVOICE = [
    "Quick Systems Pvt Ltd",
    "GSTIN: 27AAAAA0000A1Z5",
    "TAX INVOICE",
    "Invoice No: QS/2026/0780",
    "Invoice Date: 20/11/2026",
    "1 Dell Latitude 5450 Laptop i7-1365U 16 GB RAM 512 GB SSD 1 Nos 78,500.00 78,500.00",
    "2 HP ProBook 440 Laptop i5-1335U 8 GB RAM 256 GB SSD 1 Nos 62,000.00 62,000.00",
    "Serial Numbers: SNTWO01, SNTWO02",
    "Grand Total: 1,40,500.00",
]


@pytest.mark.integration
def test_history_of_each_unit_keeps_its_own_invoice_line(
    client: TestClient, auth_headers: dict, vendor_a: Vendor, laptop_type: AssetType, db: Session
):
    result = _register(client, auth_headers, make_pdf(TWO_MODEL_INVOICE))
    assert len(result["items"]) == 2, result["items"]
    for item in result["items"]:
        added = (
            db.query(AssetHistory)
            .filter(AssetHistory.asset_id == item["asset_id"], AssetHistory.action == "ADDED_TO_INVENTORY")
            .one()
        )
        assert added.metadata_json["extracted"]["description"] == item["description"]


@pytest.mark.integration
def test_asset_registered_from_an_invoice_is_dumped_not_deleted(
    client: TestClient, auth_headers: dict, vendor_a: Vendor, laptop_type: AssetType, db: Session
):
    result = _register(client, auth_headers, invoice_pdf(serials="SNLINK04, SNLINK14", number="QS/2026/0781"))
    asset_id = result["items"][0]["asset_id"]

    refused = client.delete(f"/api/assets/{asset_id}?reason=Added by mistake", headers=auth_headers)
    assert refused.status_code == 400, refused.text
    assert "Dump" in refused.json()["detail"]
    db.expire_all()
    assert db.get(Asset, asset_id) is not None
    assert db.get(InvoiceImportItem, result["items"][0]["id"]).asset_id == asset_id


@pytest.mark.integration
def test_asset_with_an_approval_request_or_a_ticket_is_dumped_not_deleted(
    client: TestClient, auth_headers: dict, available_asset: Asset, laptop_asset: Asset, monitor_asset: Asset, db: Session
):
    request = client.post(
        "/api/approvals",
        headers=auth_headers,
        json={"request_type": "DISPOSAL", "title": "Dispose", "details": "Old", "asset_id": available_asset.id, "submit": False},
    )
    assert request.status_code == 201, request.text
    assert client.post("/api/tickets", headers=auth_headers, json={"title": "Fan noise", "asset_id": laptop_asset.id}).status_code == 201

    for asset in (available_asset, laptop_asset):
        refused = client.delete(f"/api/assets/{asset.id}?reason=Added by mistake", headers=auth_headers)
        assert refused.status_code == 400, refused.text
        assert "Dump" in refused.json()["detail"]

    # An asset nothing points at can still be deleted.
    assert client.delete(f"/api/assets/{monitor_asset.id}?reason=Added by mistake", headers=auth_headers).status_code == 204
    db.expire_all()
    assert db.get(Asset, monitor_asset.id) is None


SINGLE_UNIT_INVOICE = [
    "Quick Systems Pvt Ltd",
    "GSTIN: 27AAAAA0000A1Z5",
    "TAX INVOICE",
    "Invoice No: QS/2026/0790",
    "Invoice Date: 20/11/2026",
    "1 Dell Latitude 5450 Laptop i7-1365U 16 GB RAM 512 GB SSD 1 Nos 78,500.00 78,500.00",
    "Serial Numbers: SNONE01",
    "Grand Total: 78,500.00",
]


@pytest.mark.integration
def test_single_unit_invoice_registers_one_linked_asset(
    client: TestClient, auth_headers: dict, vendor_a: Vendor, laptop_type: AssetType, db: Session
):
    result = _register(client, auth_headers, make_pdf(SINGLE_UNIT_INVOICE))
    assert [i["serial_number"] for i in result["items"]] == ["SNONE01"]
    asset = db.query(Asset).filter(Asset.serial_number == "SNONE01").one()
    assert (asset.asset_type_id, asset.status) == (laptop_type.id, "AVAILABLE")
    source = client.get(f"/api/assets/{asset.id}", headers=auth_headers).json()["source_invoice"]
    assert (source["import_id"], source["invoice_no"]) == (result["id"], "QS/2026/0790")
