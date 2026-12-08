"""Filters used by the contextual panels: the asset page and Add asset → From an invoice PDF."""

from __future__ import annotations

import io

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.asset import Asset, AssetType
from tests.integration.test_invoice_import import make_pdf


@pytest.mark.integration
def test_approval_requests_can_be_listed_for_one_asset(
    client: TestClient, auth_headers: dict, available_asset: Asset, laptop_asset: Asset
):
    for asset, title in ((available_asset, "Dispose old unit"), (laptop_asset, "Replace laptop")):
        created = client.post(
            "/api/approvals",
            headers=auth_headers,
            json={
                "request_type": "DISPOSAL" if asset is available_asset else "OTHER",
                "title": title,
                "details": "Raised from the asset page",
                "asset_id": asset.id,
                "submit": False,
            },
        )
        assert created.status_code == 201, created.text

    mine = client.get(f"/api/approvals?asset_id={available_asset.id}", headers=auth_headers)
    assert mine.status_code == 200
    assert [r["title"] for r in mine.json()] == ["Dispose old unit"]
    assert len(client.get("/api/approvals", headers=auth_headers).json()) == 2


@pytest.mark.integration
def test_tickets_can_be_listed_for_one_asset(
    client: TestClient, auth_headers: dict, available_asset: Asset, laptop_asset: Asset
):
    for asset, title in ((available_asset, "Fan noise"), (laptop_asset, "Battery swelling")):
        assert client.post("/api/tickets", headers=auth_headers, json={"title": title, "asset_id": asset.id}).status_code == 201

    rows = client.get(f"/api/tickets?asset_id={laptop_asset.id}", headers=auth_headers).json()
    assert [r["title"] for r in rows] == ["Battery swelling"]
    assert len(client.get("/api/tickets", headers=auth_headers).json()) == 2


@pytest.fixture
def printer_type(db: Session) -> AssetType:
    row = AssetType(code="PRINTER", name="Printer", is_active=True)
    db.add(row)
    db.commit()
    return row


def _upload(client: TestClient, headers: dict, data: bytes, **form):
    return client.post(
        "/api/invoice-imports",
        headers=headers,
        data={k: str(v) for k, v in form.items()},
        files={"file": ("invoice.pdf", io.BytesIO(data), "application/pdf")},
    )


UNCLASSIFIED_INVOICE = [
    "Quick Systems Pvt Ltd",
    "TAX INVOICE",
    "Invoice No: QS/2026/0999",
    "Invoice Date: 20/11/2026",
    "1 Brother HL-L2321D 2 Nos 9,000.00 18,000.00",
    "Serial Numbers: PRN0001, PRN0002",
    "Grand Total: 18,000.00",
]


@pytest.mark.integration
def test_type_chosen_on_add_asset_fills_units_the_invoice_does_not_classify(
    client: TestClient, auth_headers: dict, printer_type: AssetType
):
    without = _upload(client, auth_headers, make_pdf(UNCLASSIFIED_INVOICE))
    assert without.status_code == 201, without.text
    assert {i["asset_type_id"] for i in without.json()["items"]} == {None}

    with_type = _upload(
        client, auth_headers, make_pdf([*UNCLASSIFIED_INVOICE, "Ref: second copy"]), asset_type_id=printer_type.id
    )
    assert with_type.status_code == 201, with_type.text
    items = with_type.json()["items"]
    assert len(items) == 2
    assert {i["asset_type_id"] for i in items} == {printer_type.id}


@pytest.mark.integration
def test_unknown_asset_type_on_upload_is_refused(client: TestClient, auth_headers: dict):
    response = _upload(client, auth_headers, make_pdf(UNCLASSIFIED_INVOICE), asset_type_id=987654)
    assert response.status_code == 400
    assert "asset type" in response.json()["detail"]
