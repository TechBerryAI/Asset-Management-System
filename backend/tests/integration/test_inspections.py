"""Photo proof of condition (plan item 5), with the production photo rules switched on."""

from __future__ import annotations

import hashlib
import io
import json
from datetime import date

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.models.asset import Asset, AssetAssignment, AssetType
from app.models.audit_log import AuditLog
from app.models.employee import Employee
from app.core.security import hash_password
from app.models.files import AssetInspection, StoredFile
from app.models.user import User
from app.models.vendor import Vendor
from tests.fixtures.users import _login_headers

pytestmark = pytest.mark.photo_rules

@pytest.fixture
def auth_headers(client: TestClient, db: Session) -> dict[str, str]:
    """The signed-in person is an Admin of the IT Admin department: condition photos are IT Admin evidence."""
    db.add(
        User(
            email="itadmin@test.com",
            full_name="Admin User",
            hashed_password=hash_password("AdminPass123!"),
            role="Admin",
            department="IT Admin",
            permissions={},
            is_active=True,
        )
    )
    db.commit()
    return _login_headers(client, "itadmin@test.com", "AdminPass123!")


LAPTOP_CHECKS = {
    "screen": "OK",
    "keyboard_touchpad": "OK",
    "body_hinges": "ISSUE",
    "ports": "OK",
    "battery_charger": "OK",
    "accessories": "OK",
}


def _jpeg(width: int = 2400, height: int = 1800, color=(40, 120, 200)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), color).save(buf, format="JPEG")
    return buf.getvalue()


@pytest.fixture
def laptop(db: Session, vendor_a: Vendor, employee_a: Employee) -> Asset:
    atype = AssetType(code="LAPTOP", name="Laptop", is_active=True)
    db.add(atype)
    db.flush()
    asset = Asset(
        asset_code="AST-LAPTOP-00901",
        asset_type_id=atype.id,
        vendor_id=vendor_a.id,
        brand="Dell",
        model="Latitude 5450",
        serial_number="SN-PHOTO-1",
        status="ASSIGNED",
        condition="Refurbished",
    )
    db.add(asset)
    db.flush()
    db.add(
        AssetAssignment(
            assignment_code="ASN-90901",
            asset_id=asset.id,
            assignment_kind="employee",
            employee_id=employee_a.id,
            assigned_date=date(2026, 1, 5),
        )
    )
    db.commit()
    db.refresh(asset)
    return asset


def _inspect(client: TestClient, headers: dict, asset_id: int, stage: str, photos: int = 3, checks=None, **extra):
    files = [("photos", (f"p{i}.jpg", _jpeg(), "image/jpeg")) for i in range(photos)]
    data = {
        "asset_id": str(asset_id),
        "stage": stage,
        "overall_condition": extra.pop("overall_condition", "Good"),
        "checklist": json.dumps(checks if checks is not None else LAPTOP_CHECKS),
        "photo_labels": ["Front", "Back", "Screen on"][:photos],
        **extra,
    }
    return client.post("/api/inspections", headers=headers, data=data, files=files)


@pytest.mark.integration
def test_return_without_photos_is_refused(client: TestClient, auth_headers: dict, laptop: Asset):
    response = client.post(
        "/api/returns", headers=auth_headers, json={"asset_id": laptop.id, "return_date": date.today().isoformat()}
    )
    assert response.status_code == 400
    assert "condition check with photos is required" in response.json()["detail"]


@pytest.mark.integration
def test_return_with_a_check_is_saved_and_the_check_cannot_be_reused(
    client: TestClient, auth_headers: dict, laptop: Asset, db: Session
):
    created = _inspect(client, auth_headers, laptop.id, "RETURN")
    assert created.status_code == 201, created.text
    check = created.json()
    assert check["photo_count"] == 3
    assert [p["label"] for p in check["photos"]] == ["Front", "Back", "Screen on"]
    assert check["employee_name"]  # defaults to the current holder

    returned = client.post(
        "/api/returns",
        headers=auth_headers,
        json={"asset_id": laptop.id, "return_date": date.today().isoformat(), "inspection_id": check["id"]},
    )
    assert returned.status_code == 201, returned.text
    db.expire_all()
    row = db.get(AssetInspection, check["id"])
    assert (row.related_type, row.related_id) == ("return", returned.json()["id"])

    # The same check cannot prove a second action.
    client.post(
        "/api/assignments",
        headers=auth_headers,
        json={"asset_id": laptop.id, "employee_id": row.employee_id, "assigned_date": date.today().isoformat()},
    )
    again = client.post(
        "/api/returns",
        headers=auth_headers,
        json={"asset_id": laptop.id, "return_date": date.today().isoformat(), "inspection_id": check["id"]},
    )
    assert again.status_code == 400
    assert "already used" in again.json()["detail"]


@pytest.mark.integration
def test_too_few_photos_are_refused_and_no_checklist_is_needed(client: TestClient, auth_headers: dict, laptop: Asset):
    few = _inspect(client, auth_headers, laptop.id, "RETURN", photos=2)
    assert few.status_code == 400
    assert "at least 3 photo" in few.json()["detail"]

    # Photos and one overall condition are enough; the checklist is optional.
    without = _inspect(client, auth_headers, laptop.id, "RETURN", checks={})
    assert without.status_code == 201, without.text
    assert without.json()["checklist"] == {}


@pytest.mark.integration
def test_minor_wear_is_no_longer_an_overall_condition(client: TestClient, auth_headers: dict, laptop: Asset):
    refused = _inspect(client, auth_headers, laptop.id, "RETURN", overall_condition="Minor wear")
    assert refused.status_code == 400
    assert "Good, Damaged or Beyond repair" in refused.json()["detail"]
    template = client.get(f"/api/inspections/template?asset_id={laptop.id}&stage=RETURN", headers=auth_headers).json()
    assert template["overall_conditions"] == ["Good", "Damaged", "Beyond repair"]
    assert template["checklist"] == []


@pytest.mark.integration
def test_a_non_image_is_refused(client: TestClient, auth_headers: dict, laptop: Asset):
    response = client.post(
        "/api/inspections",
        headers=auth_headers,
        data={
            "asset_id": str(laptop.id),
            "stage": "RETURN",
            "overall_condition": "Good",
            "checklist": json.dumps(LAPTOP_CHECKS),
        },
        files=[("photos", (f"p{i}.jpg", b"not an image", "image/jpeg")) for i in range(3)],
    )
    assert response.status_code == 400
    assert "not an image" in response.json()["detail"]


@pytest.mark.integration
def test_photos_are_resized_checksummed_and_verifiable(
    client: TestClient, auth_headers: dict, laptop: Asset, db: Session
):
    check = _inspect(client, auth_headers, laptop.id, "RETURN").json()
    photo = check["photos"][0]
    assert max(photo["width"], photo["height"]) == 1600
    assert photo["uploaded_by"] == "Admin User"

    full = client.get(f"/api/files/{photo['id']}", headers=auth_headers)
    assert full.status_code == 200
    assert full.headers["content-type"] == "image/jpeg"
    assert hashlib.sha256(full.content).hexdigest() == photo["checksum_sha256"]
    thumb = client.get(f"/api/files/{photo['id']}?thumb=true", headers=auth_headers)
    assert max(Image.open(io.BytesIO(thumb.content)).size) <= 320

    verified = client.get(f"/api/files/{photo['id']}/verify", headers=auth_headers).json()
    assert verified["unchanged"] is True

    audit = db.query(AuditLog).filter(AuditLog.action == "INSPECTION_RECORDED").one()
    assert audit.asset_id == laptop.id
    assert sorted(audit.file_ids) == sorted(p["id"] for p in check["photos"])


@pytest.mark.integration
def test_inspections_and_their_photos_cannot_be_changed_or_deleted(
    client: TestClient, auth_headers: dict, laptop: Asset, db: Session
):
    check = _inspect(client, auth_headers, laptop.id, "RETURN").json()
    for sql in (
        "UPDATE asset_inspections SET overall_condition = 'Damaged' WHERE id = :id",
        "DELETE FROM asset_inspections WHERE id = :id",
    ):
        with pytest.raises(DBAPIError):
            db.execute(text(sql), {"id": check["id"]})
            db.flush()
        db.rollback()
    photo_id = check["photos"][0]["id"]
    for sql in ("DELETE FROM files WHERE id = :id", "UPDATE files SET checksum_sha256 = 'x' WHERE id = :id"):
        with pytest.raises(DBAPIError):
            db.execute(text(sql), {"id": photo_id})
            db.flush()
        db.rollback()
    assert db.get(StoredFile, photo_id) is not None


@pytest.mark.integration
def test_repair_dispatch_needs_photos_and_receipt_compares_with_dispatch(
    client: TestClient, auth_headers: dict, laptop: Asset
):
    refused = client.post(
        "/api/repairs",
        headers=auth_headers,
        json={"asset_id": laptop.id, "repair_date": date.today().isoformat(), "problem": "Hinge cracked"},
    )
    assert refused.status_code == 400

    dispatch = _inspect(client, auth_headers, laptop.id, "REPAIR_DISPATCH", overall_condition="Damaged").json()
    repair = client.post(
        "/api/repairs",
        headers=auth_headers,
        json={
            "asset_id": laptop.id,
            "repair_date": date.today().isoformat(),
            "problem": "Hinge cracked",
            "inspection_id": dispatch["id"],
        },
    )
    assert repair.status_code == 201, repair.text

    received = _inspect(client, auth_headers, laptop.id, "REPAIR_RECEIVED", overall_condition="Good").json()
    compare = client.get(f"/api/inspections/{received['id']}", headers=auth_headers).json()
    assert compare["previous"]["id"] == dispatch["id"]
    assert compare["previous"]["overall_condition"] == "Damaged"
    assert compare["current"]["overall_condition"] == "Good"

    done = client.post(
        f"/api/repairs/{repair.json()['id']}/complete",
        headers=auth_headers,
        json={"returned_date": date.today().isoformat(), "inspection_id": received["id"]},
    )
    assert done.status_code == 200, done.text


@pytest.mark.integration
def test_smaller_items_need_one_photo_and_consumables_none(
    client: TestClient, auth_headers: dict, mouse_asset: Asset, db: Session
):
    template = client.get(
        f"/api/inspections/template?asset_id={mouse_asset.id}&stage=RETURN", headers=auth_headers
    ).json()
    assert template["rule"]["required"] is True
    assert template["rule"]["min_photos"] == 1
    assert template["kind"] == "default"

    mouse_asset.asset_type.track_lifecycle = False
    db.commit()
    template = client.get(
        f"/api/inspections/template?asset_id={mouse_asset.id}&stage=RETURN", headers=auth_headers
    ).json()
    assert template["rule"]["required"] is False


@pytest.mark.integration
def test_only_admins_and_it_admins_change_the_rules(client: TestClient, auth_headers: dict, user_with_permissions, laptop: Asset):
    rules = client.get("/api/settings/inspection-rules", headers=auth_headers).json()
    rules["stages"]["RETURN"]["required"] = False
    saved = client.put("/api/settings/inspection-rules", headers=auth_headers, json=rules)
    assert saved.status_code == 200, saved.text
    returned = client.post(
        "/api/returns", headers=auth_headers, json={"asset_id": laptop.id, "return_date": date.today().isoformat()}
    )
    assert returned.status_code == 201, returned.text

    user_with_permissions(email="clerk@test.com", permissions={"returns": "write"})
    clerk = _login_headers(client, "clerk@test.com", "UserPass123!")
    assert client.put("/api/settings/inspection-rules", headers=clerk, json=rules).status_code == 403


@pytest.mark.integration
def test_people_without_lifecycle_access_cannot_take_or_see_checks(
    client: TestClient, user_with_permissions, laptop: Asset, auth_headers: dict
):
    photo_id = _inspect(client, auth_headers, laptop.id, "RETURN").json()["photos"][0]["id"]
    user_with_permissions(email="viewer@test.com", permissions={"ai_spend": "read"})
    viewer = _login_headers(client, "viewer@test.com", "UserPass123!")
    assert _inspect(client, viewer, laptop.id, "RETURN").status_code == 403
    assert client.get(f"/api/assets/{laptop.id}/inspections", headers=viewer).status_code == 403
    assert client.get(f"/api/files/{photo_id}", headers=viewer).status_code == 403


@pytest.mark.integration
@pytest.mark.parametrize(
    ("fmt", "name", "mime"),
    [("PNG", "a.png", "image/png"), ("GIF", "a.gif", "image/gif"), ("BMP", "a.bmp", "image/bmp"),
     ("TIFF", "a.tif", "image/tiff"), ("WEBP", "a.webp", "image/webp")],
)
def test_any_common_image_format_is_accepted_as_proof(
    client: TestClient, auth_headers: dict, laptop: Asset, fmt: str, name: str, mime: str
):
    buf = io.BytesIO()
    Image.new("RGB", (640, 480), (10, 120, 90)).save(buf, format=fmt)
    response = client.post(
        "/api/inspections",
        headers=auth_headers,
        data={
            "asset_id": str(laptop.id),
            "stage": "RETURN",
            "overall_condition": "Good",
            "checklist": json.dumps(LAPTOP_CHECKS),
        },
        files=[("photos", (name, buf.getvalue(), mime)) for _ in range(3)],
    )
    assert response.status_code == 201, response.text
    assert len(response.json()["photos"]) == 3
