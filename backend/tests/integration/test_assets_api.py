"""API integration tests for asset CRUD."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.models.asset import Asset, AssetHistory, AssetSpecification, AssetType
from app.schema_upgrade import apply_pending_schema
from tests.conftest import engine
from app.models.vendor import Vendor
from app.services.warranty import warranty_status


@pytest.mark.integration
def test_create_valid_asset_successfully(
    client: TestClient,
    auth_headers: dict,
    asset_type_laptop: AssetType,
    vendor_a: Vendor,
):
    response = client.post(
        "/api/assets",
        headers=auth_headers,
        json={
            "asset_type_id": asset_type_laptop.id,
            "vendor_id": vendor_a.id,
            "brand": "Dell",
            "model": "Latitude 5550",
            "serial_number": "SN-CREATE-001",
            "purchase_date": "2025-01-10",
            "purchase_cost": "65000.00",
            "received_date": "2025-01-12",
            "location": "Mumbai",
            "condition": "New",
            "specifications": {
                "processor": "Intel i7",
                "ram": "32 GB",
                "storage": "1 TB",
            },
        },
    )
    assert response.status_code == 201, response.text
    data = response.json()
    assert data["asset_code"] == "AST-CPU-00001"
    assert data["status"] == "AVAILABLE"
    assert data["serial_number"] == "SN-CREATE-001"
    assert data["specifications"]["processor"] == "Intel i7"
    assert data["specifications"]["ram"] == "32 GB"
    actions = [h["action"] for h in data["history"]]
    assert "PURCHASED" in actions
    assert "RECEIVED" in actions
    assert "ADDED_TO_INVENTORY" in actions


@pytest.mark.integration
def test_laptop_then_desktop_share_the_next_asset_number(
    client: TestClient, auth_headers: dict, vendor_a: Vendor, db: Session
):
    laptop = AssetType(code="LAPTOP", name="Laptop", is_active=True)
    desktop = AssetType(code="DESKTOP", name="Desktop", is_active=True)
    db.add_all([laptop, desktop])
    db.commit()

    first = client.post(
        "/api/assets",
        headers=auth_headers,
        json={
            "asset_type_id": laptop.id,
            "vendor_id": vendor_a.id,
            "brand": "Dell",
            "model": "Latitude",
            "serial_number": "SN-SHARE-LAP",
        },
    )
    assert first.status_code == 201, first.text
    assert first.json()["asset_code"] == "AST-LAPTOP-00001"

    second = client.post(
        "/api/assets",
        headers=auth_headers,
        json={
            "asset_type_id": desktop.id,
            "vendor_id": vendor_a.id,
            "brand": "Dell",
            "model": "Optiplex",
            "serial_number": "SN-SHARE-DSK",
        },
    )
    assert second.status_code == 201, second.text
    assert second.json()["asset_code"] == "AST-DESKTOP-00002"

    listed = client.get("/api/assets?computers=true", headers=auth_headers)
    assert listed.status_code == 200, listed.text
    codes = [row["asset_code"] for row in listed.json()]
    assert codes == ["AST-LAPTOP-00001", "AST-DESKTOP-00002"]
    assert all(row["asset_type_code"] in {"LAPTOP", "DESKTOP"} for row in listed.json())


@pytest.mark.integration
def test_duplicate_serial_number_is_rejected(
    client: TestClient,
    auth_headers: dict,
    available_asset: Asset,
    asset_type_laptop: AssetType,
):
    response = client.post(
        "/api/assets",
        headers=auth_headers,
        json={
            "asset_type_id": asset_type_laptop.id,
            "brand": "HP",
            "model": "X360",
            "serial_number": available_asset.serial_number,
        },
    )
    assert response.status_code == 400
    assert "Serial number already exists" in response.json()["detail"]


@pytest.mark.integration
def test_required_fields_are_validated(client: TestClient, auth_headers: dict):
    response = client.post(
        "/api/assets",
        headers=auth_headers,
        json={"brand": "Dell"},
    )
    assert response.status_code == 422


@pytest.mark.integration
def test_inactive_vendor_is_rejected_on_create(
    client: TestClient, auth_headers: dict, asset_type_laptop: AssetType, inactive_vendor: Vendor
):
    response = client.post(
        "/api/assets",
        headers=auth_headers,
        json={
            "asset_type_id": asset_type_laptop.id,
            "vendor_id": inactive_vendor.id,
            "brand": "Dell",
            "model": "X",
            "serial_number": "SN-INACTIVE-VENDOR",
        },
    )
    assert response.status_code == 400
    assert "Active vendor" in response.json()["detail"]


@pytest.mark.integration
def test_invalid_vendor_is_rejected(
    client: TestClient, auth_headers: dict, asset_type_laptop: AssetType
):
    response = client.post(
        "/api/assets",
        headers=auth_headers,
        json={
            "asset_type_id": asset_type_laptop.id,
            "vendor_id": 99999,
            "brand": "Dell",
            "model": "X",
            "serial_number": "SN-BAD-VENDOR",
        },
    )
    assert response.status_code == 400
    assert "Invalid vendor" in response.json()["detail"]


@pytest.mark.integration
def test_invalid_asset_type_is_rejected(client: TestClient, auth_headers: dict):
    response = client.post(
        "/api/assets",
        headers=auth_headers,
        json={
            "asset_type_id": 99999,
            "brand": "Dell",
            "model": "X",
            "serial_number": "SN-BAD-TYPE",
        },
    )
    assert response.status_code == 400
    assert "Invalid asset type" in response.json()["detail"]


@pytest.mark.integration
def test_list_and_get_asset(
    client: TestClient, auth_headers: dict, available_asset: Asset
):
    listed = client.get("/api/assets", headers=auth_headers)
    assert listed.status_code == 200
    assert any(a["id"] == available_asset.id for a in listed.json())

    detail = client.get(f"/api/assets/{available_asset.id}", headers=auth_headers)
    assert detail.status_code == 200
    assert detail.json()["asset_code"] == available_asset.asset_code


@pytest.mark.integration
def test_update_asset_stores_changes(
    client: TestClient, auth_headers: dict, available_asset: Asset, db: Session
):
    response = client.put(
        f"/api/assets/{available_asset.id}",
        headers=auth_headers,
        json={
            "brand": "Lenovo",
            "model": "ThinkPad T14",
            "serial_number": "SN-EDIT-DB-001",
            "location": "Pune Office",
            "condition": "Fair",
            "notes": "RAM upgraded after issue",
            "purchase_cost": "72000.50",
            "change_reason": "Invoice re-checked; screen scratched in transit",
            "specifications": {
                "processor": "Intel Core i7",
                "ram": "32 GB",
                "storage": "1 TB",
                "operating_system": "Windows 11 Pro",
                "other_details": {"adapter_brand": "Lenovo", "adapter_wattage": "65W"},
            },
        },
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["brand"] == "Lenovo"
    assert data["model"] == "ThinkPad T14"
    assert data["serial_number"] == "SN-EDIT-DB-001"
    assert data["location"] == "Pune Office"
    assert data["condition"] == "Fair"
    assert data["notes"] == "RAM upgraded after issue"
    assert data["specifications"]["processor"] == "Intel Core i7"
    assert data["specifications"]["other_details"]["adapter_brand"] == "Lenovo"
    assert any(h["action"] == "UPDATED" for h in data["history"])

    db.expire_all()
    saved = db.query(Asset).filter(Asset.id == available_asset.id).one()
    assert saved.brand == "Lenovo"
    assert saved.model == "ThinkPad T14"
    assert saved.serial_number == "SN-EDIT-DB-001"
    assert saved.location == "Pune Office"
    assert saved.condition == "Fair"
    assert saved.notes == "RAM upgraded after issue"
    assert saved.purchase_cost == Decimal("72000.50")
    spec = db.query(AssetSpecification).filter(AssetSpecification.asset_id == saved.id).one()
    assert spec.processor == "Intel Core i7"
    assert spec.ram == "32 GB"
    assert spec.storage == "1 TB"
    assert spec.operating_system == "Windows 11 Pro"
    assert spec.other_details == {"adapter_brand": "Lenovo", "adapter_wattage": "65W"}
    assert (
        db.query(AssetHistory)
        .filter(AssetHistory.asset_id == saved.id, AssetHistory.action == "UPDATED")
        .count()
        == 1
    )


@pytest.mark.integration
def test_dumped_asset_cannot_be_edited(
    client: TestClient, auth_headers: dict, dumped_asset: Asset
):
    response = client.put(
        f"/api/assets/{dumped_asset.id}",
        headers=auth_headers,
        json={"brand": "ShouldFail"},
    )
    assert response.status_code == 400
    assert "Cannot edit a dumped asset" in response.json()["detail"]


@pytest.mark.integration
def test_get_nonexistent_asset_returns_404(client: TestClient, auth_headers: dict):
    response = client.get("/api/assets/99999", headers=auth_headers)
    assert response.status_code == 404


@pytest.mark.integration
def test_assets_require_authentication(client: TestClient, asset_type_laptop: AssetType):
    response = client.get("/api/assets")
    assert response.status_code == 401

    response = client.post(
        "/api/assets",
        json={
            "asset_type_id": asset_type_laptop.id,
            "brand": "Dell",
            "model": "X",
            "serial_number": "SN-NO-AUTH",
        },
    )
    assert response.status_code == 401


@pytest.mark.integration
def test_create_asset_computes_warranty_expiry(
    client: TestClient,
    auth_headers: dict,
    asset_type_laptop: AssetType,
):
    response = client.post(
        "/api/assets",
        headers=auth_headers,
        json={
            "asset_type_id": asset_type_laptop.id,
            "brand": "Dell",
            "model": "Latitude 5550",
            "serial_number": "SN-WARR-001",
            "purchase_date": "2025-01-10",
            "warranty_months": 12,
        },
    )
    assert response.status_code == 201, response.text
    data = response.json()
    assert data["warranty_months"] == 12
    assert data["warranty_expiry_date"] == "2026-01-10"
    assert data["warranty_status"] == warranty_status(date(2026, 1, 10))


@pytest.mark.integration
def test_clearing_purchase_date_clears_warranty_expiry(
    client: TestClient, auth_headers: dict, available_asset: Asset
):
    set_warranty = client.put(
        f"/api/assets/{available_asset.id}",
        headers=auth_headers,
        json={"warranty_months": 12, "purchase_date": "2025-01-10"},
    )
    assert set_warranty.status_code == 200, set_warranty.text
    assert set_warranty.json()["warranty_expiry_date"] == "2026-01-10"

    cleared = client.put(
        f"/api/assets/{available_asset.id}",
        headers=auth_headers,
        json={"purchase_date": None, "change_reason": "Purchase date was entered on the wrong asset"},
    )
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["warranty_expiry_date"] is None
    assert cleared.json()["warranty_status"] == "NONE"


@pytest.mark.integration
def test_invalid_warranty_months_rejected(
    client: TestClient, auth_headers: dict, asset_type_laptop: AssetType
):
    response = client.post(
        "/api/assets",
        headers=auth_headers,
        json={
            "asset_type_id": asset_type_laptop.id,
            "brand": "Dell",
            "model": "X",
            "serial_number": "SN-WARR-BAD",
            "warranty_months": 18,
        },
    )
    assert response.status_code == 422


@pytest.mark.integration
def test_upload_download_and_delete_attachments(
    client: TestClient,
    auth_headers: dict,
    available_asset: Asset,
    db: Session,
):
    from sqlalchemy.orm import undefer

    from app.models.asset import AssetAttachment

    bill = b"%PDF-1.4 bill"
    card = b"\x89PNG\r\n\x1a\n" + b"card"

    bill_res = client.post(
        f"/api/assets/{available_asset.id}/attachments",
        headers=auth_headers,
        data={"kind": "BILL"},
        files={"file": ("invoice.pdf", bill, "application/pdf")},
    )
    assert bill_res.status_code == 201, bill_res.text
    bill_id = bill_res.json()["id"]
    assert bill_res.json()["kind"] == "BILL"

    card_res = client.post(
        f"/api/assets/{available_asset.id}/attachments",
        headers=auth_headers,
        data={"kind": "WARRANTY_CARD"},
        files={"file": ("warranty.png", card, "image/png")},
    )
    assert card_res.status_code == 201, card_res.text
    card_id = card_res.json()["id"]

    detail = client.get(f"/api/assets/{available_asset.id}", headers=auth_headers)
    assert detail.status_code == 200
    kinds = {row["kind"] for row in detail.json()["attachments"]}
    assert kinds == {"BILL", "WARRANTY_CARD"}

    downloaded = client.get(
        f"/api/assets/{available_asset.id}/attachments/{bill_id}",
        headers=auth_headers,
    )
    assert downloaded.status_code == 200
    assert downloaded.content == bill
    assert "attachment;" in downloaded.headers["content-disposition"]
    hidden = client.get(f"/api/assets/{available_asset.id}/attachments/{bill_id}")
    assert hidden.status_code == 401
    db.expire_all()
    stored = (
        db.query(AssetAttachment)
        .options(undefer(AssetAttachment.file_data))
        .filter(AssetAttachment.id == bill_id)
        .one()
    )
    assert stored.file_data == bill
    assert stored.size_bytes == len(bill)

    deleted = client.delete(
        f"/api/assets/{available_asset.id}/attachments/{card_id}",
        headers=auth_headers,
    )
    assert deleted.status_code == 204
    remaining = client.get(f"/api/assets/{available_asset.id}", headers=auth_headers).json()["attachments"]
    assert [row["id"] for row in remaining] == [bill_id]


@pytest.mark.integration
def test_reject_oversize_and_wrong_mime_attachments(
    client: TestClient,
    auth_headers: dict,
    available_asset: Asset,
    monkeypatch,
):
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "max_upload_bytes", 20)

    too_big = client.post(
        f"/api/assets/{available_asset.id}/attachments",
        headers=auth_headers,
        data={"kind": "BILL"},
        files={"file": ("invoice.pdf", b"012345678901234567890", "application/pdf")},
    )
    assert too_big.status_code == 400
    assert "10 MB" in too_big.json()["detail"]

    wrong_type = client.post(
        f"/api/assets/{available_asset.id}/attachments",
        headers=auth_headers,
        data={"kind": "BILL"},
        files={"file": ("notes.txt", b"hello", "text/plain")},
    )
    assert wrong_type.status_code == 400
    assert "PDF" in wrong_type.json()["detail"]

    disguised = client.post(
        f"/api/assets/{available_asset.id}/attachments",
        headers=auth_headers,
        data={"kind": "BILL"},
        files={"file": ("invoice.pdf", b"<html>no", "application/pdf")},
    )
    assert disguised.status_code == 400
    assert "contents" in disguised.json()["detail"]


@pytest.mark.integration
def test_cannot_attach_to_dumped_asset(
    client: TestClient, auth_headers: dict, dumped_asset: Asset
):
    response = client.post(
        f"/api/assets/{dumped_asset.id}/attachments",
        headers=auth_headers,
        data={"kind": "BILL"},
        files={"file": ("invoice.pdf", b"%PDF-1.4 x", "application/pdf")},
    )
    assert response.status_code == 400
    assert "dumped" in response.json()["detail"].lower()


@pytest.mark.integration
def test_delete_asset_removes_its_history(
    client: TestClient, auth_headers: dict, available_asset: Asset, db: Session
):
    history_count = (
        db.query(AssetHistory).filter(AssetHistory.asset_id == available_asset.id).count()
    )
    assert history_count > 0
    db.execute(
        text(
            """
            CREATE OR REPLACE FUNCTION prevent_history_mutation()
            RETURNS TRIGGER AS $$
            BEGIN
                RAISE EXCEPTION 'asset_history is immutable — append new events only';
            END;
            $$ LANGUAGE plpgsql
            """
        )
    )
    db.execute(text("DROP TRIGGER IF EXISTS trg_asset_history_no_delete ON asset_history"))
    db.execute(
        text(
            """
            CREATE TRIGGER trg_asset_history_no_delete
            BEFORE DELETE ON asset_history
            FOR EACH ROW EXECUTE PROCEDURE prevent_history_mutation()
            """
        )
    )
    db.commit()
    try:
        apply_pending_schema(engine)
        response = client.delete(f"/api/assets/{available_asset.id}?reason=Added%20by%20mistake", headers=auth_headers)
        assert response.status_code == 204, response.text
        db.expire_all()
        assert db.get(Asset, available_asset.id) is None
        assert db.query(AssetHistory).filter(AssetHistory.asset_id == available_asset.id).count() == 0
        assert (
            db.query(AssetSpecification).filter(AssetSpecification.asset_id == available_asset.id).count()
            == 0
        )
    finally:
        db.rollback()
        db.execute(text("DROP TRIGGER IF EXISTS trg_asset_history_no_delete ON asset_history"))
        db.commit()


@pytest.mark.integration
def test_delete_assigned_asset_is_rejected(
    client: TestClient, auth_headers: dict, assigned_asset: Asset
):
    response = client.delete(f"/api/assets/{assigned_asset.id}?reason=Added%20by%20mistake", headers=auth_headers)
    assert response.status_code == 400
    assert "Use Dump to retire it" in response.json()["detail"]


@pytest.mark.integration
def test_asset_with_lifecycle_history_cannot_be_deleted(
    client: TestClient, auth_headers: dict, available_asset: Asset, employee_a, db: Session
):
    assigned = client.post(
        "/api/assignments",
        headers=auth_headers,
        json={"asset_id": available_asset.id, "employee_id": employee_a.id, "assigned_date": "2025-07-01"},
    )
    assert assigned.status_code == 201, assigned.text
    returned = client.post(
        "/api/returns",
        headers=auth_headers,
        json={"asset_id": available_asset.id, "return_date": "2025-07-10"},
    )
    assert returned.status_code == 201, returned.text

    response = client.delete(f"/api/assets/{available_asset.id}?reason=Added%20by%20mistake", headers=auth_headers)
    assert response.status_code == 400
    assert "Use Dump to retire it" in response.json()["detail"]
    db.expire_all()
    assert db.get(Asset, available_asset.id) is not None
    assert db.query(AssetHistory).filter(AssetHistory.asset_id == available_asset.id).count() >= 2


@pytest.mark.integration
def test_dumped_or_cancelled_repair_asset_cannot_be_deleted(
    client: TestClient, auth_headers: dict, available_asset: Asset
):
    repair = client.post(
        "/api/repairs",
        headers=auth_headers,
        json={"asset_id": available_asset.id, "repair_date": "2025-07-01", "problem": "Wrong entry"},
    )
    assert repair.status_code == 201, repair.text
    cancelled = client.post(
        f"/api/repairs/{repair.json()['id']}/cancel",
        headers=auth_headers,
        json={"cancel_date": "2025-07-01", "reason": "Created by mistake"},
    )
    assert cancelled.status_code == 200, cancelled.text

    response = client.delete(f"/api/assets/{available_asset.id}?reason=Added%20by%20mistake", headers=auth_headers)
    assert response.status_code == 400


@pytest.mark.integration
def test_asset_list_says_which_assets_can_be_deleted(
    client: TestClient, auth_headers: dict, laptop_asset: Asset, assigned_asset: Asset
):
    # assigned_asset is the available_asset fixture after it has been assigned.
    rows = {row["id"]: row for row in client.get("/api/assets", headers=auth_headers).json()}
    assert rows[laptop_asset.id]["can_delete"] is True
    assert rows[assigned_asset.id]["can_delete"] is False



@pytest.mark.integration
def test_asset_location_uses_the_existing_spelling(
    client: TestClient, auth_headers: dict, asset_type_laptop: AssetType, employee_a
):
    created = client.post(
        "/api/assets",
        headers=auth_headers,
        json={
            "asset_type_id": asset_type_laptop.id,
            "brand": "Dell",
            "model": "X",
            "serial_number": "SN-LOC-1",
            "condition": "New",
            "location": f"  {employee_a.location.upper()} ",
        },
    )
    assert created.status_code == 201, created.text
    assert created.json()["location"] == employee_a.location


def _stock_count_asset(db: Session, asset_type: AssetType, code: str) -> Asset:
    asset = Asset(
        asset_code=code,
        asset_type_id=asset_type.id,
        brand="Not recorded",
        model="Not recorded",
        serial_number=None,
        status="AVAILABLE",
        condition="New",
    )
    db.add(asset)
    db.commit()
    db.refresh(asset)
    return asset


@pytest.mark.integration
def test_adding_an_asset_still_requires_a_serial_and_starts_as_new(
    client: TestClient, auth_headers: dict, asset_type_laptop: AssetType
):
    base = {"asset_type_id": asset_type_laptop.id, "brand": "Dell", "model": "OptiPlex 7010"}
    assert client.post("/api/assets", headers=auth_headers, json=base).status_code == 422
    blank = client.post("/api/assets", headers=auth_headers, json={**base, "serial_number": ""})
    assert blank.status_code == 422

    created = client.post("/api/assets", headers=auth_headers, json={**base, "serial_number": "SN-DEFAULT-NEW"})
    assert created.status_code == 201, created.text
    assert created.json()["condition"] == "New"


@pytest.mark.integration
def test_asset_without_a_serial_is_listed_shown_filtered_and_exported(
    client: TestClient, auth_headers: dict, db: Session, available_asset: Asset, asset_type_mouse: AssetType
):
    pending = _stock_count_asset(db, asset_type_mouse, "AST-MOUSE-00001")
    _stock_count_asset(db, asset_type_mouse, "AST-MOUSE-00002")

    rows = client.get("/api/assets", headers=auth_headers).json()
    assert {row["asset_code"]: row["serial_number"] for row in rows} == {
        "AST-CPU-00001": "SN-AVAILABLE-001",
        "AST-MOUSE-00001": None,
        "AST-MOUSE-00002": None,
    }
    waiting = client.get("/api/assets", headers=auth_headers, params={"no_serial": "true"}).json()
    assert [row["asset_code"] for row in waiting] == ["AST-MOUSE-00001", "AST-MOUSE-00002"]

    detail = client.get(f"/api/assets/{pending.id}", headers=auth_headers)
    assert detail.status_code == 200, detail.text
    assert detail.json()["serial_number"] is None

    csv_text = client.get("/api/reports/complete-assets?period=all&format=csv", headers=auth_headers).text
    mouse_lines = [line for line in csv_text.splitlines() if line.startswith("AST-MOUSE-00001,")]
    assert mouse_lines and "Not recorded" in mouse_lines[0]


@pytest.mark.integration
def test_a_missing_serial_can_be_added_later_but_a_recorded_one_is_never_cleared(
    client: TestClient, auth_headers: dict, db: Session, asset_type_mouse: AssetType
):
    pending = _stock_count_asset(db, asset_type_mouse, "AST-MOUSE-00001")
    url = f"/api/assets/{pending.id}"

    still_empty = client.put(url, headers=auth_headers, json={"serial_number": "  ", "location": "IT Store"})
    assert still_empty.status_code == 200, still_empty.text
    assert still_empty.json()["serial_number"] is None
    assert still_empty.json()["location"] == "IT Store"

    added = client.put(url, headers=auth_headers, json={"serial_number": " MS-123 "})
    assert added.status_code == 200, added.text
    assert added.json()["serial_number"] == "MS-123"

    cleared = client.put(url, headers=auth_headers, json={"serial_number": ""})
    assert cleared.status_code == 400
    assert cleared.json()["detail"] == "Serial number is required"
    db.expire_all()
    assert db.get(Asset, pending.id).serial_number == "MS-123"


@pytest.mark.integration
def test_assets_can_be_assigned_to_the_server_room_and_listed_there(
    client: TestClient, auth_headers: dict, available_asset: Asset, db: Session
):
    assigned = client.post(
        "/api/assets/server-room",
        headers=auth_headers,
        json={"asset_ids": [available_asset.id], "assigned": True, "in_use": False},
    )
    assert assigned.status_code == 200, assigned.text
    assert assigned.json()[0]["in_server_room"] is True
    assert assigned.json()[0]["server_room_in_use"] is False
    assert assigned.json()[0]["location"] == "Server Room"

    marked = client.post(
        "/api/assets/server-room",
        headers=auth_headers,
        json={"asset_ids": [available_asset.id], "assigned": True, "in_use": True},
    )
    assert marked.status_code == 200, marked.text
    assert marked.json()[0]["server_room_in_use"] is True
    db.expire_all()
    assert (
        db.query(AssetHistory)
        .filter(AssetHistory.asset_id == available_asset.id, AssetHistory.action == "SERVER_ROOM_ASSIGNED")
        .count()
        == 1
    )

    listed = client.get("/api/assets?server_room=true", headers=auth_headers)
    assert listed.status_code == 200, listed.text
    assert [row["id"] for row in listed.json()] == [available_asset.id]

    detail = client.get(f"/api/assets/{available_asset.id}", headers=auth_headers)
    assert detail.status_code == 200
    assert detail.json()["in_server_room"] is True
    assert detail.json()["server_room_in_use"] is True
    assert detail.json()["location"] == "Server Room"

    removed = client.post(
        "/api/assets/server-room",
        headers=auth_headers,
        json={"asset_ids": [available_asset.id], "assigned": False},
    )
    assert removed.status_code == 200, removed.text
    assert removed.json()[0]["in_server_room"] is False
    assert removed.json()[0]["server_room_in_use"] is False
    db.expire_all()
    assert db.get(Asset, available_asset.id).in_server_room is False
    assert db.get(Asset, available_asset.id).server_room_in_use is False
    assert (
        db.query(AssetHistory)
        .filter(AssetHistory.asset_id == available_asset.id, AssetHistory.action == "SERVER_ROOM_REMOVED")
        .count()
        == 1
    )
