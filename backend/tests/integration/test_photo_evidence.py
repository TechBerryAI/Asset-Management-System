"""Task 5: photo evidence is IT Admin only, and only an IT Admin can override it, with a reason.

Runs with the real photo rules (return and repair dispatch need photos), on the local test database.
"""

from __future__ import annotations

import io
import json
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import jwt as pyjwt
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.core.access import department_permissions
from app.core.security import hash_password
from app.models.asset import Asset, AssetAssignment, AssetHistory, AssetReturn, AssetType
from app.models.audit_log import AuditLog
from app.models.employee import Employee
from app.models.files import AssetInspection, StoredFile
from app.models.user import User
from app.models.vendor import Vendor
from tests.fixtures.users import _login_headers

pytestmark = [pytest.mark.photo_rules, pytest.mark.integration]

PASSWORD = "UserPass123!"
HASHED = hash_password(PASSWORD)
REASON = "The camera is broken and the laptop is sealed for shipping"
TODAY = date.today().isoformat()


def _jpeg() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (800, 600), (40, 120, 200)).save(buf, format="JPEG")
    return buf.getvalue()


def _upload(client: TestClient, headers: dict, asset_id: int, stage: str, photos: int = 3, **extra):
    files = [("photos", (f"p{i}.jpg", _jpeg(), "image/jpeg")) for i in range(photos)]
    data = {
        "asset_id": str(asset_id),
        "stage": stage,
        "overall_condition": "Good",
        "checklist": json.dumps({}),
        "photo_labels": ["Front", "Back", "Screen on"][:photos],
        **extra,
    }
    return client.post("/api/inspections", headers=headers, data=data, files=files)


class Person:
    """An account in the test database. It signs in the first time its headers are needed."""

    def __init__(self, client: TestClient, user: User):
        self.user = user
        self._client = client
        self._headers: dict | None = None

    @property
    def headers(self) -> dict:
        if self._headers is None:
            self._headers = _login_headers(self._client, self.user.email, PASSWORD)
        return self._headers


def _account(db: Session, client: TestClient, email: str, department: str | None, role: str = "User", permissions=None) -> Person:
    perms = department_permissions(department) if permissions is None else permissions
    user = User(
        email=email,
        full_name=email.split("@")[0].replace(".", " ").title(),
        hashed_password=HASHED,
        role=role,
        department=department,
        permissions={} if role == "Admin" else perms,
        is_active=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return Person(client, user)


@pytest.fixture
def staff(db: Session, client: TestClient) -> SimpleNamespace:
    lifecycle = {"assets": "write", "assignments": "write", "returns": "write", "repairs": "write"}
    return SimpleNamespace(
        it=_account(db, client, "rahul.it@test.com", "IT Admin"),
        it_admin_role=_account(db, client, "root.it@test.com", "IT Admin", role="Admin"),
        ops=_account(db, client, "olivia.ops@test.com", "Operations"),
        accounts=_account(db, client, "anil.accounts@test.com", "Accounts"),
        hr=_account(db, client, "hema.hr@test.com", "HR"),
        # A plain employee login that happens to be allowed to use the lifecycle screens.
        plain=_account(db, client, "pia.plain@test.com", None, permissions=lifecycle),
        nobody=_account(db, client, "nina.nobody@test.com", None, permissions={}),
        # The Admin role alone is not an IT Admin.
        admin_only=_account(db, client, "boss.admin@test.com", None, role="Admin"),
    )


@pytest.fixture
def fleet(db: Session, vendor_a: Vendor, employee_a: Employee) -> SimpleNamespace:
    atype = AssetType(code="LAPTOP", name="Laptop", is_active=True)
    db.add(atype)
    db.flush()

    def make(code: str, serial: str, status: str) -> Asset:
        asset = Asset(
            asset_code=code,
            asset_type_id=atype.id,
            vendor_id=vendor_a.id,
            brand="Dell",
            model="Latitude 5450",
            serial_number=serial,
            status=status,
            condition="Refurbished",
        )
        db.add(asset)
        db.flush()
        return asset

    assigned = make("AST-LAPTOP-00911", "SN-EVID-1", "ASSIGNED")
    spare = make("AST-LAPTOP-00912", "SN-EVID-2", "AVAILABLE")
    db.add(
        AssetAssignment(
            assignment_code="ASN-91101",
            asset_id=assigned.id,
            assignment_kind="employee",
            employee_id=employee_a.id,
            assigned_date=date(2026, 1, 5),
        )
    )
    db.commit()
    return SimpleNamespace(assigned=assigned, spare=spare, employee=employee_a)


def _return(client: TestClient, headers: dict, asset_id: int, **extra):
    return client.post("/api/returns", headers=headers, json={"asset_id": asset_id, "return_date": TODAY, **extra})


def _override_rows(db: Session, asset_id: int | None = None) -> list[AuditLog]:
    db.expire_all()
    query = db.query(AuditLog).filter(AuditLog.action == "PHOTO_OVERRIDE")
    if asset_id is not None:
        query = query.filter(AuditLog.asset_id == asset_id)
    return query.order_by(AuditLog.id).all()


def _status(db: Session, asset: Asset) -> str:
    db.expire_all()
    return db.get(Asset, asset.id).status


# --------------------------------------------------------------------------- 1 and 2


@pytest.mark.parametrize("who", ["it", "it_admin_role"])
def test_1_an_it_admin_can_use_the_photo_evidence_screens(client, staff, fleet, who):
    headers = getattr(staff, who).headers
    template = client.get(f"/api/inspections/template?asset_id={fleet.assigned.id}&stage=RETURN", headers=headers)
    assert template.status_code == 200, template.text
    assert template.json()["rule"]["required"] is True and template.json()["rule"]["min_photos"] == 3
    assert client.get(f"/api/assets/{fleet.assigned.id}/inspections", headers=headers).json() == []

    check = _upload(client, headers, fleet.assigned.id, "RETURN").json()
    photo = check["photos"][0]["id"]
    assert client.get(f"/api/inspections/{check['id']}", headers=headers).status_code == 200
    assert client.get(f"/api/files/{photo}", headers=headers).status_code == 200
    assert client.get(f"/api/files/{photo}/verify", headers=headers).json()["unchanged"] is True
    assert len(client.get(f"/api/assets/{fleet.assigned.id}/inspections", headers=headers).json()) == 1


def test_2_an_it_admin_can_upload_a_valid_photograph(client, staff, fleet, db: Session):
    response = _upload(client, staff.it.headers, fleet.assigned.id, "RETURN")
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["photo_count"] == 3 and body["inspected_by"] == staff.it.user.full_name
    assert body["inspected_by_email"] == "rahul.it@test.com"
    assert db.query(StoredFile).filter(StoredFile.entity_type == "inspection").count() == 3
    # Too few photos are still refused: the existing rule is kept.
    assert _upload(client, staff.it.headers, fleet.assigned.id, "RETURN", photos=2).status_code == 400


# --------------------------------------------------------------------------- 3 to 7


def test_3_a_required_photograph_cannot_be_skipped_without_an_override(client, staff, fleet, db: Session):
    for extra in ({}, {"photo_override_reason": None}):
        refused = _return(client, staff.it.headers, fleet.assigned.id, **extra)
        assert refused.status_code == 400
        assert "condition check with photos is required" in refused.json()["detail"]
        assert "override" in refused.json()["detail"]
    assert _status(db, fleet.assigned) == "ASSIGNED"
    assert db.query(AssetReturn).count() == 0
    assert _override_rows(db) == []


def test_4_an_it_admin_can_override_when_photos_cannot_be_provided(client, staff, fleet, db: Session):
    done = _return(client, staff.it.headers, fleet.assigned.id, photo_override_reason=f"  {REASON}  ")
    assert done.status_code == 201, done.text
    assert _status(db, fleet.assigned) == "AVAILABLE"
    assert db.query(AssetReturn).count() == 1
    # An override is not a photo: no check, no stored file, and the asset shows no photographs.
    assert db.query(AssetInspection).count() == 0
    assert db.query(StoredFile).filter(StoredFile.entity_type == "inspection").count() == 0
    assert client.get(f"/api/assets/{fleet.assigned.id}/inspections", headers=staff.it.headers).json() == []


@pytest.mark.parametrize("blank", ["", "   ", "\n\t  "])
def test_5_a_blank_override_reason_is_refused(client, staff, fleet, db: Session, blank):
    refused = _return(client, staff.it.headers, fleet.assigned.id, photo_override_reason=blank)
    assert refused.status_code == 400
    assert "reason" in refused.json()["detail"].lower()
    assert _status(db, fleet.assigned) == "ASSIGNED"
    assert db.query(AssetReturn).count() == 0
    assert _override_rows(db) == []


def test_6_an_override_writes_the_correct_audit_entry(client, staff, fleet, db: Session):
    before = datetime.now(timezone.utc) - timedelta(seconds=5)
    assert _return(client, staff.it.headers, fleet.assigned.id, photo_override_reason=REASON).status_code == 201
    (row,) = _override_rows(db, fleet.assigned.id)
    assert row.actor_user_id == staff.it.user.id
    assert row.actor_name == staff.it.user.full_name and row.actor_email == "rahul.it@test.com"
    assert row.asset_id == fleet.assigned.id and row.entity_type == "asset"
    assert row.reason == REASON
    assert row.created_at >= before
    assert row.details["stage"] == "RETURN" and row.details["reason"] == REASON
    assert row.details["overridden_by_user_id"] == staff.it.user.id
    assert row.details["photos_provided"] == 0 and row.details["related_type"] == "return"
    assert REASON in row.summary
    # Its own record, not folded into the return it allowed.
    assert "actions" not in row.details
    others = db.query(AuditLog).filter(AuditLog.asset_id == fleet.assigned.id, AuditLog.id != row.id).count()
    assert others >= 1
    # It also shows on the asset's timeline, as an override and not as an upload.
    history = (
        db.query(AssetHistory)
        .filter(AssetHistory.asset_id == fleet.assigned.id, AssetHistory.action == "PHOTO_OVERRIDE")
        .one()
    )
    assert REASON in history.description
    # The record cannot be changed or removed.
    for sql in ("UPDATE audit_log SET reason = 'changed' WHERE id = :id", "DELETE FROM audit_log WHERE id = :id"):
        with pytest.raises(DBAPIError):
            db.execute(text(sql), {"id": row.id})
            db.flush()
        db.rollback()


def test_7_an_override_belongs_to_the_right_asset_and_stage(client, staff, fleet, db: Session):
    sent = client.post(
        "/api/repairs",
        headers=staff.it.headers,
        json={"asset_id": fleet.spare.id, "repair_date": TODAY, "problem": "Fan noise", "photo_override_reason": REASON},
    )
    assert sent.status_code == 201, sent.text
    (row,) = _override_rows(db)
    assert row.asset_id == fleet.spare.id
    assert row.details["stage"] == "REPAIR_DISPATCH" and row.details["stage_label"] == "Sent for repair"
    assert row.details["related_type"] == "repair" and row.details["related_id"] == sent.json()["id"]
    assert row.details["asset_code"] == fleet.spare.asset_code
    # The other asset has none, and the timeline of this asset shows it.
    assert _override_rows(db, fleet.assigned.id) == []
    spare_history = client.get(f"/api/assets/{fleet.spare.id}/history", headers=staff.it.headers).json()["items"]
    assert [r["action"] for r in spare_history].count("PHOTO_OVERRIDE") == 1
    other_history = client.get(f"/api/assets/{fleet.assigned.id}/history", headers=staff.it.headers).json()["items"]
    assert "PHOTO_OVERRIDE" not in [r["action"] for r in other_history]


def test_7b_every_photo_stage_can_be_overridden_and_is_recorded_with_its_stage(client, staff, fleet, db: Session):
    admin = staff.it_admin_role.headers
    rules = client.get("/api/settings/inspection-rules", headers=admin).json()
    for stage in rules["stages"].values():
        stage["required"] = True
    assert client.put("/api/settings/inspection-rules", headers=admin, json=rules).status_code == 200

    h = staff.it.headers
    spare = fleet.spare.id
    steps = [
        ("ISSUE", client.post("/api/assignments", headers=h, json={"asset_id": spare, "employee_id": fleet.employee.id, "assigned_date": TODAY, "photo_override_reason": REASON})),
        ("RETURN", _return(client, h, spare, photo_override_reason=REASON)),
        ("REPAIR_DISPATCH", client.post("/api/repairs", headers=h, json={"asset_id": spare, "repair_date": TODAY, "problem": "Fan", "photo_override_reason": REASON})),
    ]
    repair_id = steps[-1][1].json()["id"]
    steps.append(("REPAIR_RECEIVED", client.post(f"/api/repairs/{repair_id}/complete", headers=h, json={"returned_date": TODAY, "photo_override_reason": REASON})))
    steps.append(("DISPOSAL", client.post("/api/dump", headers=h, json={"asset_id": spare, "dump_date": TODAY, "reason": "Beyond repair", "photo_override_reason": REASON})))
    for stage, response in steps:
        assert response.status_code in (200, 201), (stage, response.text)
    assert [r.details["stage"] for r in _override_rows(db, spare)] == [s for s, _ in steps]
    assert db.query(AssetInspection).count() == 0


def test_an_override_is_refused_where_no_photo_is_required_or_next_to_a_check(client, staff, fleet, db: Session):
    # Issuing is not a photo stage in the rules, so there is nothing to override.
    refused = client.post(
        "/api/assignments",
        headers=staff.it.headers,
        json={"asset_id": fleet.spare.id, "employee_id": fleet.employee.id, "assigned_date": TODAY, "photo_override_reason": REASON},
    )
    assert refused.status_code == 400 and "nothing to override" in refused.json()["detail"]
    assert _status(db, fleet.spare) == "AVAILABLE"

    check = _upload(client, staff.it.headers, fleet.assigned.id, "RETURN").json()
    both = _return(client, staff.it.headers, fleet.assigned.id, inspection_id=check["id"], photo_override_reason=REASON)
    assert both.status_code == 400 and "not both" in both.json()["detail"]
    assert _override_rows(db) == []


# --------------------------------------------------------------------------- 8 to 11


def _everything_is_refused(client: TestClient, who: Person, fleet, check: dict, expected: int = 403):
    h = who.headers
    asset = fleet.assigned.id
    photo = check["photos"][0]["id"]
    calls = [
        client.get(f"/api/inspections/template?asset_id={asset}&stage=RETURN", headers=h),
        _upload(client, h, asset, "RETURN"),
        client.get(f"/api/assets/{asset}/inspections", headers=h),
        client.get(f"/api/inspections/{check['id']}", headers=h),
        client.get(f"/api/files/{photo}", headers=h),
        client.get(f"/api/files/{photo}?thumb=true", headers=h),
        client.get(f"/api/files/{photo}/verify", headers=h),
    ]
    assert [c.status_code for c in calls] == [expected] * len(calls), [c.text for c in calls]


@pytest.mark.parametrize("who", ["ops", "accounts", "hr"])
def test_8_other_departments_cannot_use_photo_evidence(client, staff, fleet, db: Session, who):
    check = _upload(client, staff.it.headers, fleet.assigned.id, "RETURN").json()
    person = getattr(staff, who)
    _everything_is_refused(client, person, fleet, check)
    # A step that needs photographs cannot be finished by them, and they cannot override it.
    needs = _return(client, person.headers, fleet.assigned.id)
    assert needs.status_code == 403
    assert "IT Admin" in needs.json()["detail"] or "write access" in needs.json()["detail"]
    skipped = _return(client, person.headers, fleet.assigned.id, photo_override_reason=REASON)
    assert skipped.status_code == 403
    assert _status(db, fleet.assigned) == "ASSIGNED" and _override_rows(db) == []


def test_8b_operations_is_told_to_ask_an_it_admin(client, staff, fleet):
    refused = _return(client, staff.ops.headers, fleet.assigned.id)
    assert refused.status_code == 403
    assert "only an IT Admin can provide it" in refused.json()["detail"]


@pytest.mark.parametrize("who", ["plain", "nobody"])
def test_9_ordinary_employees_cannot_use_photo_evidence(client, staff, fleet, db: Session, who):
    check = _upload(client, staff.it.headers, fleet.assigned.id, "RETURN").json()
    person = getattr(staff, who)
    _everything_is_refused(client, person, fleet, check)
    assert _return(client, person.headers, fleet.assigned.id, photo_override_reason=REASON).status_code == 403
    assert _status(db, fleet.assigned) == "ASSIGNED" and _override_rows(db) == []


def test_10_direct_api_requests_from_unauthorized_callers_are_rejected(client, staff, fleet, db: Session):
    check = _upload(client, staff.it.headers, fleet.assigned.id, "RETURN").json()
    photo = check["photos"][0]["id"]
    anonymous = [
        client.get(f"/api/inspections/template?asset_id={fleet.assigned.id}&stage=RETURN"),
        client.post("/api/inspections", data={"asset_id": str(fleet.assigned.id), "stage": "RETURN", "overall_condition": "Good"}),
        client.get(f"/api/assets/{fleet.assigned.id}/inspections"),
        client.get(f"/api/files/{photo}"),
        client.post("/api/returns", json={"asset_id": fleet.assigned.id, "return_date": TODAY, "photo_override_reason": REASON}),
    ]
    assert [r.status_code for r in anonymous] == [401] * len(anonymous)
    bad = {"Authorization": "Bearer not-a-real-token"}
    assert client.get(f"/api/files/{photo}", headers=bad).status_code == 401
    # The Admin role on its own is not an IT Admin.
    _everything_is_refused(client, staff.admin_only, fleet, check)
    assert _return(client, staff.admin_only.headers, fleet.assigned.id, photo_override_reason=REASON).status_code == 403
    assert _return(client, staff.admin_only.headers, fleet.assigned.id).status_code == 403
    # An IT Admin who is switched off loses access straight away, even with a token already issued.
    headers = staff.it.headers
    staff.it.user.is_active = False
    db.commit()
    assert client.get(f"/api/files/{photo}", headers=headers).status_code == 401
    assert _status(db, fleet.assigned) == "ASSIGNED" and _override_rows(db) == []


def test_11_client_side_claims_cannot_change_who_is_an_it_admin(client, staff, fleet, db: Session):
    forged = {
        **staff.ops.headers,
        "X-Department": "IT Admin",
        "X-User-Department": "IT Admin",
        "X-Role": "Admin",
    }
    claims = {"photo_override_reason": REASON, "department": "IT Admin", "role": "Admin", "is_it_admin": True}
    refused = client.post(
        "/api/returns?department=IT%20Admin&role=Admin",
        headers=forged,
        json={"asset_id": fleet.assigned.id, "return_date": TODAY, **claims},
    )
    assert refused.status_code == 403
    upload = _upload(client, forged, fleet.assigned.id, "RETURN", department="IT Admin", role="Admin")
    assert upload.status_code == 403
    template = client.get(
        f"/api/inspections/template?asset_id={fleet.assigned.id}&stage=RETURN&department=IT%20Admin", headers=forged
    )
    assert template.status_code == 403
    # A check taken by an IT Admin cannot be borrowed by someone else either.
    check = _upload(client, staff.it.headers, fleet.assigned.id, "RETURN").json()
    borrowed = _return(client, forged, fleet.assigned.id, inspection_id=check["id"])
    assert borrowed.status_code == 403
    # Nor can anyone give themselves the department.
    own = client.put(f"/api/users/{staff.ops.user.id}", headers=staff.ops.headers, json={"department": "IT Admin"})
    assert own.status_code == 403
    db.expire_all()
    assert db.get(User, staff.ops.user.id).department == "Operations"
    # A token signed with another key is not trusted, whatever claims it carries.
    fake = pyjwt.encode(
        {"sub": "olivia.ops@test.com", "department": "IT Admin", "role": "Admin"}, "x" * 48, algorithm="HS256"
    )
    photo = check["photos"][0]["id"]
    assert client.get(f"/api/files/{photo}", headers={"Authorization": f"Bearer {fake}"}).status_code == 401
    assert _status(db, fleet.assigned) == "ASSIGNED" and _override_rows(db) == []


# --------------------------------------------------------------------------- 12


def test_12_existing_uploads_and_workflows_keep_working(client, staff, fleet, db: Session):
    # The photo requirements stay as they were: return and repair dispatch need 3 photos on a laptop.
    expected = {
        "RETURN": (True, 3),
        "REPAIR_DISPATCH": (True, 3),
        "ISSUE": (False, 3),
        "REPAIR_RECEIVED": (False, 3),
        "DISPOSAL": (False, 2),
    }
    for stage, wanted in expected.items():
        url = f"/api/inspections/template?asset_id={fleet.assigned.id}&stage={stage}"
        rule = client.get(url, headers=staff.it.headers).json()["rule"]
        assert (rule["required"], rule["min_photos"]) == wanted, stage

    # A return with a real check is saved and the check is linked to it.
    check = _upload(client, staff.it.headers, fleet.assigned.id, "RETURN").json()
    returned = _return(client, staff.it.headers, fleet.assigned.id, inspection_id=check["id"])
    assert returned.status_code == 201, returned.text
    db.expire_all()
    row = db.get(AssetInspection, check["id"])
    assert (row.related_type, row.related_id) == ("return", returned.json()["id"])
    assert _override_rows(db) == []

    # Steps that need no photographs are not touched for anyone with the usual access.
    issued = client.post(
        "/api/assignments",
        headers=staff.ops.headers,
        json={"asset_id": fleet.spare.id, "employee_id": fleet.employee.id, "assigned_date": TODAY},
    )
    assert issued.status_code == 201, issued.text
    assert client.get("/api/assets", headers=staff.ops.headers).status_code == 200
    # The rules can still be read by anyone signed in. The Admin role or the IT Admin department changes them.
    rules = client.get("/api/settings/inspection-rules", headers=staff.ops.headers)
    assert rules.status_code == 200
    assert client.put("/api/settings/inspection-rules", headers=staff.ops.headers, json=rules.json()).status_code == 403
    assert client.put("/api/settings/inspection-rules", headers=staff.admin_only.headers, json=rules.json()).status_code == 200
    assert client.put("/api/settings/inspection-rules", headers=staff.it.headers, json=rules.json()).status_code == 200


# --------------------------------------------------------------------------- 13 and 14


@pytest.fixture
def mail(monkeypatch) -> list[dict]:
    """A fake mail server, so nothing real is ever sent. It records what would have gone out."""
    from app.services import notifications
    from app.services.mail import SmtpConfig

    sent: list[dict] = []

    def fake_send(config, *, to, cc, subject, body, attachments=None, reply_to=None):
        sent.append({"to": to, "attachments": attachments or []})

    ready = SmtpConfig(
        host="smtp.test", port=587, use_tls=True, username="it@company.example.com", password="x",
        from_address="it@company.example.com",
    )
    monkeypatch.setattr(notifications, "send_message", fake_send)
    monkeypatch.setattr(notifications, "smtp_config", lambda db: ready)
    return sent


def test_13_repair_photos_cannot_be_listed_or_emailed_by_anyone_but_an_it_admin(client, staff, fleet, db: Session, mail):
    vendor = Vendor(
        vendor_code="VEN-REP",
        name="QuickFix Services",
        contact_person="Ravi",
        email="info@quickfix.example.com",
        repair_email="repairs@quickfix.example.com",
        expected_reply_days=2,
        status="Active",
    )
    db.add(vendor)
    db.commit()
    db.refresh(vendor)
    check = _upload(client, staff.it.headers, fleet.spare.id, "REPAIR_DISPATCH").json()
    started = client.post(
        "/api/repairs",
        headers=staff.it.headers,
        json={
            "asset_id": fleet.spare.id,
            "repair_date": TODAY,
            "problem": "Screen flickers",
            "repair_vendor": vendor.name,
            "inspection_id": check["id"],
        },
    )
    assert started.status_code == 201, started.text
    repair_id = started.json()["id"]
    photo_ids = [p["id"] for p in check["photos"]]
    assert len(photo_ids) == 3

    def draft(person: Person) -> dict:
        response = client.get(f"/api/repairs/{repair_id}/email-draft?vendor_id={vendor.id}", headers=person.headers)
        assert response.status_code == 200, response.text
        return response.json()

    def send(person: Person, files: list[int]):
        d = draft(person)
        return client.post(
            f"/api/repairs/{repair_id}/email",
            headers=person.headers,
            json={
                "vendor_id": vendor.id,
                "to": d["to"],
                "cc": d["cc"],
                "subject": d["subject"],
                "body": d["body"],
                "attachment_file_ids": files,
            },
        )

    # Anyone else is not shown the photos and cannot have the server attach them.
    for who in (staff.ops, staff.admin_only):
        assert draft(who)["attachments"] == []
        refused = send(who, photo_ids)
        assert refused.status_code == 403, refused.text
        assert refused.json()["detail"] == "Photo evidence is handled by IT Admin users only."
    assert mail == []
    assert client.get(f"/api/repairs/{repair_id}/email-draft", headers=staff.nobody.headers).status_code == 403

    # What they could already do, the vendor email without photographs, still works.
    plain = send(staff.ops, [])
    assert plain.status_code == 201, plain.text
    assert plain.json()["attachment_file_ids"] == [] and mail[-1]["attachments"] == []

    # An IT Admin sees the photographs and can attach them. The mail server here is a fake.
    assert [a["id"] for a in draft(staff.it)["attachments"]] == photo_ids
    sent = send(staff.it, photo_ids)
    assert sent.status_code == 201, sent.text
    assert sent.json()["attachment_file_ids"] == photo_ids
    assert len(mail[-1]["attachments"]) == 3


def test_14_lifecycle_work_that_needs_no_photographs_keeps_its_existing_permissions(
    client, staff, fleet, db: Session
):
    spare = fleet.spare.id
    # Lost and found are not photo stages: Operations keeps doing them, people without write access do not.
    lost_body = {"asset_id": spare, "lost_date": TODAY, "reason": "Left in a taxi"}
    assert client.post("/api/lost", headers=staff.nobody.headers, json=lost_body).status_code == 403
    lost = client.post("/api/lost", headers=staff.ops.headers, json=lost_body)
    assert lost.status_code == 200, lost.text
    found = client.post(
        "/api/found", headers=staff.ops.headers, json={"asset_id": spare, "found_date": TODAY, "reason": "Handed in"}
    )
    assert found.status_code == 200, found.text
    assert _status(db, fleet.spare) == "AVAILABLE"

    # An IT Admin sends it for repair with photographs; editing and cancelling that repair needs none.
    check = _upload(client, staff.it.headers, spare, "REPAIR_DISPATCH").json()
    started = client.post(
        "/api/repairs",
        headers=staff.it.headers,
        json={"asset_id": spare, "repair_date": TODAY, "problem": "Screen flickers", "inspection_id": check["id"]},
    )
    assert started.status_code == 201, started.text
    repair_id = started.json()["id"]
    edit = {"problem": "Screen flickers and the fan is loud"}
    assert client.put(f"/api/repairs/{repair_id}", headers=staff.nobody.headers, json=edit).status_code == 403
    assert client.put(f"/api/repairs/{repair_id}", headers=staff.ops.headers, json=edit).status_code == 200
    cancel = {"cancel_date": TODAY, "reason": "No longer needed"}
    assert client.post(f"/api/repairs/{repair_id}/cancel", headers=staff.nobody.headers, json=cancel).status_code == 403
    cancelled = client.post(f"/api/repairs/{repair_id}/cancel", headers=staff.ops.headers, json=cancel)
    assert cancelled.status_code == 200, cancelled.text
    assert _status(db, fleet.spare) == "AVAILABLE"

    # Reassigning to another person is not a photo stage either, and keeps its own permission.
    other = Employee(
        employee_code="EMP777",
        name="Bob Stone",
        email="bob.stone@company.com",
        department="Engineering",
        designation="Engineer",
        location="Mumbai",
        joining_date=date(2024, 1, 15),
        status="Active",
    )
    db.add(other)
    db.commit()
    db.refresh(other)
    move = {"asset_id": fleet.assigned.id, "new_employee_id": other.id, "reassignment_date": TODAY, "reason": "Moved teams"}
    assert client.post("/api/reassign", headers=staff.nobody.headers, json=move).status_code == 403
    moved = client.post("/api/reassign", headers=staff.ops.headers, json=move)
    assert moved.status_code == 201, moved.text
    assert _override_rows(db) == []


# --------------------------------------------------------------------------- 15 to 20: who changes the photo rules

RULES_URL = "/api/settings/inspection-rules"


def _rules(client: TestClient, person: Person) -> dict:
    response = client.get(RULES_URL, headers=person.headers)
    assert response.status_code == 200, response.text
    return response.json()


def _settings_rows(db: Session) -> list[AuditLog]:
    db.expire_all()
    return db.query(AuditLog).filter(AuditLog.action == "SETTINGS_CHANGED").order_by(AuditLog.id).all()


def _everything_off(rules: dict) -> dict:
    """The change a non-IT-Admin would want: no step needs photographs any more."""
    wanted = json.loads(json.dumps(rules))
    for stage in wanted["stages"].values():
        stage["required"] = False
    return wanted


def test_15_an_it_admin_can_change_the_photo_rules_and_it_is_audited(client, staff, db: Session):
    rules = _rules(client, staff.it)
    assert _settings_rows(db) == []

    rules["stages"]["ISSUE"] = {"required": True, "min_photos": 2}
    saved = client.put(RULES_URL, headers=staff.it.headers, json=rules)
    assert saved.status_code == 200, saved.text
    assert saved.json()["stages"]["ISSUE"] == {"required": True, "min_photos": 2}
    # Anyone signed in can still read what was saved.
    assert _rules(client, staff.hr)["stages"]["ISSUE"] == {"required": True, "min_photos": 2}
    rows = _settings_rows(db)
    assert len(rows) == 1
    assert "condition-check rules" in (rows[0].summary or "")
    assert rows[0].actor_user_id == staff.it.user.id and rows[0].actor_email == "rahul.it@test.com"

    # An Admin who is also in the IT Admin department can too.
    rules["stages"]["ISSUE"] = {"required": False, "min_photos": 0}
    again = client.put(RULES_URL, headers=staff.it_admin_role.headers, json=rules)
    assert again.status_code == 200, again.text
    assert _rules(client, staff.it)["stages"]["ISSUE"] == {"required": False, "min_photos": 0}
    assert len(_settings_rows(db)) == 2

    # The Admin role on its own (no department) can too, and the audit row carries that person.
    rules["stages"]["ISSUE"] = {"required": True, "min_photos": 1}
    by_admin = client.put(RULES_URL, headers=staff.admin_only.headers, json=rules)
    assert by_admin.status_code == 200, by_admin.text
    assert _rules(client, staff.it)["stages"]["ISSUE"] == {"required": True, "min_photos": 1}
    rows = _settings_rows(db)
    assert len(rows) == 3 and rows[-1].actor_email == "boss.admin@test.com"


def test_15b_the_existing_rule_validation_still_applies(client, staff, db: Session):
    rules = _rules(client, staff.it)
    bad_choice = client.put(RULES_URL, headers=staff.it.headers, json={**rules, "applies_to": "everything"})
    assert bad_choice.status_code in (400, 422)
    too_many = json.loads(json.dumps(rules))
    too_many["stages"]["RETURN"]["min_photos"] = 99
    refused = client.put(RULES_URL, headers=staff.it.headers, json=too_many)
    assert refused.status_code == 400 and "0 to" in refused.json()["detail"]
    assert _rules(client, staff.it) == rules and _settings_rows(db) == []


def test_16_only_an_admin_or_an_it_admin_can_change_the_photo_rules(client, staff, db: Session):
    before = _rules(client, staff.it)
    wanted = _everything_off(before)

    callers = {
        "Operations": staff.ops,
        "Accounts": staff.accounts,
        "HR": staff.hr,
        "no department": staff.plain,
        "no access at all": staff.nobody,
    }
    for label, person in callers.items():
        refused = client.put(RULES_URL, headers=person.headers, json=wanted)
        assert refused.status_code == 403, (label, refused.text)
        assert refused.json()["detail"] == "Only an Admin or an IT Admin can change the photo rules.", label

    # Claims sent by the browser change nothing: a User cannot become an Admin or an IT Admin by saying so.
    forged = {**staff.ops.headers, "X-Department": "IT Admin", "X-User-Department": "IT Admin", "X-Role": "Admin"}
    claims = {**wanted, "department": "IT Admin", "role": "Admin", "is_it_admin": True}
    assert client.put(f"{RULES_URL}?department=IT%20Admin&role=Admin", headers=forged, json=claims).status_code == 403
    # Not signed in, or a token that is not ours.
    assert client.put(RULES_URL, json=wanted).status_code == 401
    assert client.put(RULES_URL, headers={"Authorization": "Bearer not-a-real-token"}, json=wanted).status_code == 401

    # Nothing changed, nothing was recorded, and the photo requirement still holds.
    assert _rules(client, staff.it) == before
    assert _settings_rows(db) == []


def test_16b_the_admin_role_can_change_the_rules_in_any_department_and_it_is_audited(client, staff, db: Session):
    ops_admin = _account(db, client, "boss.ops@test.com", "Operations", role="Admin")
    hr_admin = _account(db, client, "boss.hr@test.com", "HR", role="Admin")
    wanted = _rules(client, staff.it)

    people = {"no department": staff.admin_only, "Operations": ops_admin, "HR": hr_admin}
    for index, (label, person) in enumerate(people.items(), start=1):
        wanted["stages"]["ISSUE"] = {"required": index % 2 == 1, "min_photos": index}
        saved = client.put(RULES_URL, headers=person.headers, json=wanted)
        assert saved.status_code == 200, (label, saved.text)
        assert _rules(client, staff.hr)["stages"]["ISSUE"] == wanted["stages"]["ISSUE"], label
    assert [row.actor_email for row in _settings_rows(db)] == ["boss.admin@test.com", "boss.ops@test.com", "boss.hr@test.com"]


def test_17b_a_switched_off_admin_cannot_change_the_rules(client, staff, db: Session):
    headers = staff.admin_only.headers  # signed in while the account was still active
    before = _rules(client, staff.it)

    staff.admin_only.user.is_active = False
    db.commit()
    assert client.put(RULES_URL, headers=headers, json=_everything_off(before)).status_code in (401, 403)

    staff.admin_only.user.is_active = True
    db.commit()
    assert _rules(client, staff.it) == before and _settings_rows(db) == []


def test_17_a_switched_off_it_admin_cannot_change_the_rules(client, staff, db: Session):
    from fastapi import HTTPException

    from app.services import inspections

    headers = staff.it.headers  # signed in while the account was still active
    before = _rules(client, staff.it)
    wanted = _everything_off(before)

    staff.it.user.is_active = False
    db.commit()
    # The account is no longer accepted at all (401), which is stronger than a 403.
    refused = client.put(RULES_URL, headers=headers, json=wanted)
    assert refused.status_code in (401, 403)
    # And the rule itself refuses an inactive IT Admin if a request ever reached it.
    with pytest.raises(HTTPException) as caught:
        inspections.save_rules(db, wanted, staff.it.user.full_name, actor=staff.it.user)
    assert caught.value.status_code == 403
    db.rollback()

    staff.it.user.is_active = True
    db.commit()
    assert _rules(client, staff.it_admin_role) == before
    assert _settings_rows(db) == []


def test_18_the_service_itself_refuses_anyone_but_an_active_admin_or_it_admin(client, staff, db: Session):
    from fastapi import HTTPException

    from app.services import inspections

    ops_admin = _account(db, client, "boss.ops@test.com", "Operations", role="Admin")
    off_admin = _account(db, client, "off.admin@test.com", None, role="Admin")
    off_it = _account(db, client, "off.it@test.com", "IT Admin")
    off_admin.user.is_active = False
    off_it.user.is_active = False
    db.commit()
    before = _rules(client, staff.it)
    wanted = _everything_off(before)

    for actor in (
        None,
        staff.ops.user,
        staff.accounts.user,
        staff.hr.user,
        staff.plain.user,
        staff.nobody.user,
        off_admin.user,
        off_it.user,
    ):
        with pytest.raises(HTTPException) as caught:
            inspections.save_rules(db, wanted, "someone", actor=actor)
        assert caught.value.status_code == 403
    db.rollback()
    assert _rules(client, staff.it) == before and _settings_rows(db) == []

    # An active Admin (in any department, or none) and an active IT Admin pass the same call.
    for count, actor in enumerate((staff.admin_only.user, ops_admin.user, staff.it.user), start=1):
        saved = inspections.save_rules(db, wanted, actor.full_name, actor=actor)
        assert all(not stage["required"] for stage in saved["stages"].values())
        assert len(_settings_rows(db)) == count


def test_19_there_is_no_other_way_to_change_the_photo_rules(client, staff):
    import pathlib
    import re

    from fastapi.routing import APIRoute

    from app.main import app

    # One route changes them, and it is the one that is protected.
    mutating = {"POST", "PUT", "PATCH", "DELETE"}
    routes = [
        (sorted(route.methods & mutating), route.path)
        for route in app.routes
        if isinstance(route, APIRoute)
        and route.methods & mutating
        and re.search(r"inspection[-_]rules", route.path)
    ]
    assert routes == [(["PUT"], RULES_URL)]
    for method in ("post", "patch", "delete"):
        assert getattr(client, method)(RULES_URL, headers=staff.it.headers).status_code == 405
    assert client.put("/api/settings/inspection_rules", headers=staff.it.headers, json={}).status_code == 404

    # The setting is only ever written by the service that owns it. A new writer fails this test
    # until someone has looked at who may call it.
    root = pathlib.Path(__file__).resolve().parents[2] / "app"
    sources = {path.relative_to(root).as_posix(): path.read_text(encoding="utf-8") for path in root.rglob("*.py")}
    writers = sorted(name for name, body in sources.items() if "put_setting(" in body and name != "services/app_settings.py")
    assert writers == [
        "services/approvals.py",
        "services/inspections.py",
        "services/notifications.py",
        "services/tasqberry.py",
    ]
    assert sources["services/inspections.py"].count("put_setting(") == 1
    direct = sorted(
        name
        for name, body in sources.items()
        if re.search(r"AppSetting\(|(UPDATE|INSERT INTO|DELETE FROM) app_settings", body)
    )
    assert direct == ["models/files.py", "services/app_settings.py"]


def test_20_changing_the_rules_gives_the_admin_role_no_photo_evidence_privileges(client, staff, fleet, db: Session):
    admin = staff.admin_only  # Admin role, no department
    rules = _rules(client, admin)
    rules["stages"]["ISSUE"] = {"required": True, "min_photos": 2}
    assert client.put(RULES_URL, headers=admin.headers, json=rules).status_code == 200  # may manage the rules

    # ... but is still not an IT Admin: no photo evidence of any kind, no override, no finishing a photo step.
    check = _upload(client, staff.it.headers, fleet.assigned.id, "RETURN").json()
    _everything_is_refused(client, admin, fleet, check)
    assert _return(client, admin.headers, fleet.assigned.id, photo_override_reason=REASON).status_code == 403
    assert _return(client, admin.headers, fleet.assigned.id).status_code == 403
    assert _return(client, admin.headers, fleet.assigned.id, inspection_id=check["id"]).status_code == 403
    assert _status(db, fleet.assigned) == "ASSIGNED" and _override_rows(db) == []

    # The IT Admin department does both: changes the rules and completes the photo step.
    rules["stages"]["ISSUE"] = {"required": False, "min_photos": 0}
    assert client.put(RULES_URL, headers=staff.it.headers, json=rules).status_code == 200
    done = _return(client, staff.it.headers, fleet.assigned.id, inspection_id=check["id"])
    assert done.status_code == 201, done.text
