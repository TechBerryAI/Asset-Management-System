"""Windows Agent enrolment, heartbeat, location, and admin APIs."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.asset import Asset, AssetAssignment
from app.models.employee import Employee
from app.models.user import User
from app.services.agent_devices import create_provisioning_code
from app.schemas.agent import ProvisioningCodeCreate


def _iso(dt: datetime | None = None) -> str:
    value = dt or datetime.now(timezone.utc)
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _device_payload(device_id: str | None = None, serial: str | None = "SN-AGENT-1") -> dict:
    return {
        "deviceId": device_id or str(uuid4()),
        "hostname": "LAPTOP-TEST-01",
        "manufacturer": "Contoso",
        "model": "Book 14",
        "serialNumber": serial,
        "osEdition": "Windows 11 Pro",
        "osVersion": "10.0.26100",
        "osArchitecture": "X64",
        "agentVersion": "1.0.0",
        "collectedAt": _iso(),
    }


def _issue_code(db: Session, admin_user: User, asset: Asset) -> str:
    _row, plaintext = create_provisioning_code(
        db,
        ProvisioningCodeCreate(asset_id=asset.id, expires_in_hours=24),
        admin_user,
    )
    return plaintext


def _enroll(client: TestClient, code: str, device: dict | None = None) -> tuple[dict, dict]:
    payload = device or _device_payload()
    response = client.post(
        "/api/agent/v1/enroll",
        json={"provisioningCode": code, "device": payload},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert "serverDeviceId" in body
    assert body["credential"]["token"]
    headers = {"Authorization": f"Bearer {body['credential']['token']}"}
    return body, headers


@pytest.mark.integration
def test_provisioning_code_generation_and_expiration(
    client: TestClient,
    auth_headers: dict,
    db: Session,
    admin_user: User,
    laptop_asset: Asset,
    monkeypatch,
):
    response = client.post(
        "/api/agent/provisioning-codes",
        headers=auth_headers,
        json={"asset_id": laptop_asset.id, "expires_in_hours": 1},
    )
    assert response.status_code == 201, response.text
    data = response.json()
    assert data["code"]
    assert data["status"] == "active"
    assert data["asset_id"] == laptop_asset.id
    public_id = data["public_id"]

    # Expire via service clock by rewriting expires_at.
    from app.models.agent import AgentProvisioningCode

    row = db.query(AgentProvisioningCode).filter(AgentProvisioningCode.public_id == public_id).one()
    row.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db.commit()

    enroll = client.post(
        "/api/agent/v1/enroll",
        json={"provisioningCode": data["code"], "device": _device_payload()},
    )
    assert enroll.status_code == 400


@pytest.mark.integration
def test_successful_registration_and_duplicate(
    client: TestClient,
    db: Session,
    admin_user: User,
    laptop_asset: Asset,
):
    code = _issue_code(db, admin_user, laptop_asset)
    device = _device_payload(serial=laptop_asset.serial_number)
    body, headers = _enroll(client, code, device)
    assert body["serverDeviceId"]

    # Same client device id again with a fresh code should conflict while registered.
    code2 = _issue_code(db, admin_user, laptop_asset)
    again = client.post(
        "/api/agent/v1/enroll",
        json={"provisioningCode": code2, "device": device},
    )
    assert again.status_code == 409

    # Heartbeat works with device credential.
    hb = client.post(
        "/api/agent/v1/heartbeat",
        headers=headers,
        json={
            "deviceId": device["deviceId"],
            "sentAt": _iso(),
            "agentVersion": "1.0.1",
            "pendingEventCount": 0,
            "locationStatus": "allowed",
        },
    )
    assert hb.status_code == 200, hb.text
    assert "serverTime" in hb.json()


@pytest.mark.integration
def test_invalid_provisioning_code(client: TestClient, laptop_asset: Asset):
    response = client.post(
        "/api/agent/v1/enroll",
        json={"provisioningCode": "AAAA-BBBB-CCCC", "device": _device_payload()},
    )
    assert response.status_code == 400


@pytest.mark.integration
def test_device_auth_rejects_device_id_alone_and_bad_token(
    client: TestClient,
    db: Session,
    admin_user: User,
    laptop_asset: Asset,
):
    code = _issue_code(db, admin_user, laptop_asset)
    device = _device_payload()
    body, _headers = _enroll(client, code, device)

    # device id alone is not authentication
    bare = client.post(
        "/api/agent/v1/heartbeat",
        json={
            "deviceId": device["deviceId"],
            "sentAt": _iso(),
            "agentVersion": "1.0.0",
            "pendingEventCount": 0,
            "locationStatus": "allowed",
        },
    )
    assert bare.status_code == 401
    assert bare.json()["error"]["code"] == "credential_invalid"

    bad = client.post(
        "/api/agent/v1/heartbeat",
        headers={"Authorization": f"Bearer {body['serverDeviceId']}.not-the-secret"},
        json={
            "deviceId": device["deviceId"],
            "sentAt": _iso(),
            "agentVersion": "1.0.0",
            "pendingEventCount": 0,
            "locationStatus": "allowed",
        },
    )
    assert bad.status_code == 401
    assert bad.json()["error"]["code"] == "credential_invalid"


@pytest.mark.integration
def test_location_submission_validation_consent_and_duplicates(
    client: TestClient,
    db: Session,
    admin_user: User,
    laptop_asset: Asset,
):
    code = _issue_code(db, admin_user, laptop_asset)
    device = _device_payload()
    _body, headers = _enroll(client, code, device)

    # Explicit denial / withdrawn consent must block location.
    assert (
        client.post(
            "/api/agent/v1/heartbeat",
            headers=headers,
            json={
                "deviceId": device["deviceId"],
                "sentAt": _iso(),
                "agentVersion": "1.0.0",
                "pendingEventCount": 1,
                "locationStatus": "notAuthorised",
            },
        ).status_code
        == 200
    )
    event_id = str(uuid4())
    denied = client.post(
        "/api/agent/v1/location",
        headers=headers,
        json={
            "eventId": event_id,
            "deviceId": device["deviceId"],
            "recordedAt": _iso(),
            "latitude": 19.076,
            "longitude": 72.8777,
            "accuracyMeters": 25,
            "source": "WiFi",
            "isApproximate": False,
        },
    )
    assert denied.status_code == 409

    # Heartbeat with allowed consent.
    assert (
        client.post(
            "/api/agent/v1/heartbeat",
            headers=headers,
            json={
                "deviceId": device["deviceId"],
                "sentAt": _iso(),
                "agentVersion": "1.0.0",
                "pendingEventCount": 1,
                "locationStatus": "allowed",
            },
        ).status_code
        == 200
    )

    # Invalid latitude
    bad_lat = client.post(
        "/api/agent/v1/location",
        headers=headers,
        json={
            "eventId": str(uuid4()),
            "deviceId": device["deviceId"],
            "recordedAt": _iso(),
            "latitude": 120,
            "longitude": 72.0,
            "accuracyMeters": 10,
            "source": "WiFi",
            "isApproximate": False,
        },
    )
    assert bad_lat.status_code == 422

    # Null island
    null_island = client.post(
        "/api/agent/v1/location",
        headers=headers,
        json={
            "eventId": str(uuid4()),
            "deviceId": device["deviceId"],
            "recordedAt": _iso(),
            "latitude": 0,
            "longitude": 0,
            "accuracyMeters": 10,
            "source": "Unknown",
            "isApproximate": True,
        },
    )
    assert null_island.status_code == 422

    # Too old
    old = client.post(
        "/api/agent/v1/location",
        headers=headers,
        json={
            "eventId": str(uuid4()),
            "deviceId": device["deviceId"],
            "recordedAt": _iso(datetime.now(timezone.utc) - timedelta(days=10)),
            "latitude": 19.0,
            "longitude": 73.0,
            "accuracyMeters": 10,
            "source": "WiFi",
            "isApproximate": False,
        },
    )
    assert old.status_code == 400

    # Accepted
    event_id = str(uuid4())
    ok = client.post(
        "/api/agent/v1/location",
        headers=headers,
        json={
            "eventId": event_id,
            "deviceId": device["deviceId"],
            "recordedAt": _iso(),
            "latitude": 19.076,
            "longitude": 72.8777,
            "accuracyMeters": 25,
            "source": "WiFi",
            "isApproximate": False,
        },
    )
    assert ok.status_code == 200, ok.text
    assert ok.json() == {"eventId": event_id, "status": "accepted"}

    # Duplicate is success
    dup = client.post(
        "/api/agent/v1/location",
        headers=headers,
        json={
            "eventId": event_id,
            "deviceId": device["deviceId"],
            "recordedAt": _iso(),
            "latitude": 19.076,
            "longitude": 72.8777,
            "accuracyMeters": 25,
            "source": "WiFi",
            "isApproximate": False,
        },
    )
    assert dup.status_code == 200
    assert dup.json()["status"] == "duplicate"

    # Consent withdrawn clears current location for display.
    assert (
        client.post(
            "/api/agent/v1/heartbeat",
            headers=headers,
            json={
                "deviceId": device["deviceId"],
                "sentAt": _iso(),
                "agentVersion": "1.0.0",
                "pendingEventCount": 0,
                "locationStatus": "denied",
            },
        ).status_code
        == 200
    )
    refused = client.post(
        "/api/agent/v1/location",
        headers=headers,
        json={
            "eventId": str(uuid4()),
            "deviceId": device["deviceId"],
            "recordedAt": _iso(),
            "latitude": 19.1,
            "longitude": 72.9,
            "accuracyMeters": 20,
            "source": "WiFi",
            "isApproximate": False,
        },
    )
    assert refused.status_code == 409


@pytest.mark.integration
def test_location_accepts_agent_wire_sources_and_rejects_ip(
    client: TestClient,
    db: Session,
    admin_user: User,
    laptop_asset: Asset,
):
    """Windows Agent sends lower-case sources; IP / obfuscated must never persist."""
    code = _issue_code(db, admin_user, laptop_asset)
    device = _device_payload(serial=f"SN-WIRE-{uuid4().hex[:8]}")
    _body, headers = _enroll(client, code, device)
    assert (
        client.post(
            "/api/agent/v1/heartbeat",
            headers=headers,
            json={
                "deviceId": device["deviceId"],
                "sentAt": _iso(),
                "agentVersion": "1.0.0",
                "pendingEventCount": 0,
                "locationStatus": "allowed",
            },
        ).status_code
        == 200
    )

    wifi_event = str(uuid4())
    wifi = client.post(
        "/api/agent/v1/location",
        headers=headers,
        json={
            "eventId": wifi_event,
            "deviceId": device["deviceId"],
            "recordedAt": _iso(),
            "latitude": 19.08,
            "longitude": 72.88,
            "accuracyMeters": 40,
            "source": "wifi",
            "isApproximate": False,
        },
    )
    assert wifi.status_code == 200, wifi.text
    assert wifi.json()["status"] == "accepted"

    for bad_source in ("ip", "IpAddress", "obfuscated", "Obfuscated"):
        rejected = client.post(
            "/api/agent/v1/location",
            headers=headers,
            json={
                "eventId": str(uuid4()),
                "deviceId": device["deviceId"],
                "recordedAt": _iso(),
                "latitude": 19.09,
                "longitude": 72.89,
                "accuracyMeters": 5000,
                "source": bad_source,
                "isApproximate": True,
            },
        )
        assert rejected.status_code == 422, bad_source

    approx_unknown = client.post(
        "/api/agent/v1/location",
        headers=headers,
        json={
            "eventId": str(uuid4()),
            "deviceId": device["deviceId"],
            "recordedAt": _iso(),
            "latitude": 19.1,
            "longitude": 72.9,
            "accuracyMeters": 5000,
            "source": "unknown",
            "isApproximate": True,
        },
    )
    assert approx_unknown.status_code == 422


@pytest.mark.integration
def test_admin_device_list_history_association_revoke_and_permissions(
    client: TestClient,
    auth_headers: dict,
    db: Session,
    admin_user: User,
    normal_user: User,
    laptop_asset: Asset,
    employee_a: Employee,
):
    # Assign asset so employee shows on the device row.
    asn = AssetAssignment(
        assignment_code="ASN-AGENT-0001",
        asset_id=laptop_asset.id,
        employee_id=employee_a.id,
        assigned_date=datetime.now(timezone.utc).date(),
        assignment_kind="employee",
        assigned_by="Admin User",
    )
    laptop_asset.status = "ASSIGNED"
    db.add(asn)
    db.commit()

    code = _issue_code(db, admin_user, laptop_asset)
    device = _device_payload(serial=laptop_asset.serial_number)
    enrolled, headers = _enroll(client, code, device)

    client.post(
        "/api/agent/v1/heartbeat",
        headers=headers,
        json={
            "deviceId": device["deviceId"],
            "sentAt": _iso(),
            "agentVersion": "1.2.0",
            "pendingEventCount": 0,
            "locationStatus": "allowed",
        },
    )
    event_id = str(uuid4())
    client.post(
        "/api/agent/v1/location",
        headers=headers,
        json={
            "eventId": event_id,
            "deviceId": device["deviceId"],
            "recordedAt": _iso(),
            "latitude": 19.0,
            "longitude": 73.0,
            "accuracyMeters": 15,
            "source": "WiFi",
            "isApproximate": False,
        },
    )

    # Non-admin blocked
    login = client.post(
        "/api/auth/login",
        data={"username": normal_user.email, "password": "UserPass123!"},
    )
    user_headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    forbidden = client.get("/api/agent/devices", headers=user_headers)
    assert forbidden.status_code == 403

    devices = client.get("/api/agent/devices", headers=auth_headers)
    assert devices.status_code == 200
    rows = devices.json()
    assert len(rows) == 1
    assert rows[0]["hostname"] == "LAPTOP-TEST-01"
    assert rows[0]["asset_code"] == laptop_asset.asset_code
    assert rows[0]["employee_name"] == employee_a.name
    assert rows[0]["last_latitude"] == 19.0
    assert rows[0]["agent_version"] == "1.2.0"

    detail = client.get(
        f"/api/agent/devices/{enrolled['serverDeviceId']}",
        headers=auth_headers,
    )
    assert detail.status_code == 200
    detail_body = detail.json()
    assert detail_body["location_health"] in {
        "reporting",
        "stale",
        "no_location_received",
    }
    assert detail_body["employee_code"] == employee_a.employee_code
    assert detail_body["employee_department"] == employee_a.department
    assert detail_body["credential_status"] == "valid"
    assert detail_body["policy"]["location_interval_minutes"] >= 1
    assert detail_body["assignment_status"] == "assigned"

    history = client.get(
        f"/api/agent/devices/{enrolled['serverDeviceId']}/location-history",
        headers=auth_headers,
    )
    assert history.status_code == 200
    history_body = history.json()
    assert history_body["total"] == 1
    assert len(history_body["items"]) == 1

    # Polling-style fetch must not spam audit; intentional view is opt-in.
    history_view = client.get(
        f"/api/agent/devices/{enrolled['serverDeviceId']}/location-history",
        headers=auth_headers,
        params={"record_view": "true"},
    )
    assert history_view.status_code == 200
    history_view_again = client.get(
        f"/api/agent/devices/{enrolled['serverDeviceId']}/location-history",
        headers=auth_headers,
        params={"record_view": "true"},
    )
    assert history_view_again.status_code == 200

    activity = client.get(
        f"/api/agent/devices/{enrolled['serverDeviceId']}/activity",
        headers=auth_headers,
        params={"meaningful_only": "true"},
    )
    assert activity.status_code == 200
    activity_body = activity.json()
    assert isinstance(activity_body["items"], list)
    assert activity_body["total"] >= 1
    assert activity_body["limit"] == 15
    assert "category" in activity_body["items"][0]
    assert "title" in activity_body["items"][0]
    assert all(
        item["action"] != "AGENT_LOCATION_HISTORY_VIEWED" for item in activity_body["items"]
    )

    export = client.get(
        f"/api/agent/devices/{enrolled['serverDeviceId']}/location-history/export",
        headers=auth_headers,
    )
    assert export.status_code == 200
    assert "text/csv" in export.headers.get("content-type", "")
    assert b"latitude" in export.content

    # Reassign / associate stays on same asset (smoke).
    assoc = client.post(
        f"/api/agent/devices/{enrolled['serverDeviceId']}/associate",
        headers=auth_headers,
        json={"asset_id": laptop_asset.id},
    )
    assert assoc.status_code == 200

    disable = client.post(
        f"/api/agent/devices/{enrolled['serverDeviceId']}/disable",
        headers=auth_headers,
    )
    assert disable.status_code == 200
    assert disable.json()["registration_status"] == "disabled"

    enable = client.post(
        f"/api/agent/devices/{enrolled['serverDeviceId']}/enable",
        headers=auth_headers,
    )
    assert enable.status_code == 200
    assert enable.json()["registration_status"] == "registered"

    revoke = client.post(
        f"/api/agent/devices/{enrolled['serverDeviceId']}/revoke",
        headers=auth_headers,
    )
    assert revoke.status_code == 200
    assert revoke.json()["registration_status"] == "revoked"

    revoke_again = client.post(
        f"/api/agent/devices/{enrolled['serverDeviceId']}/revoke",
        headers=auth_headers,
    )
    assert revoke_again.status_code == 400

    hb = client.post(
        "/api/agent/v1/heartbeat",
        headers=headers,
        json={
            "deviceId": device["deviceId"],
            "sentAt": _iso(),
            "agentVersion": "1.2.0",
            "pendingEventCount": 0,
            "locationStatus": "allowed",
        },
    )
    assert hb.status_code == 410
    assert hb.json()["error"]["code"] == "credential_revoked"

    # Revoke provisioning code endpoint
    created = client.post(
        "/api/agent/provisioning-codes",
        headers=auth_headers,
        json={"asset_id": laptop_asset.id},
    )
    assert created.status_code == 201
    deleted = client.delete(
        f"/api/agent/provisioning-codes/{created.json()['public_id']}",
        headers=auth_headers,
    )
    assert deleted.status_code == 200
    assert deleted.json()["status"] == "revoked"


@pytest.mark.integration
def test_alias_heartbeat_and_location_paths(
    client: TestClient,
    db: Session,
    admin_user: User,
    laptop_asset: Asset,
):
    code = _issue_code(db, admin_user, laptop_asset)
    device = _device_payload()
    _body, headers = _enroll(client, code, device)
    client.post(
        "/api/agent/heartbeat",
        headers=headers,
        json={
            "deviceId": device["deviceId"],
            "sentAt": _iso(),
            "agentVersion": "1.0.0",
            "pendingEventCount": 0,
            "locationStatus": "allowed",
        },
    ).raise_for_status()
    event_id = str(uuid4())
    response = client.post(
        "/api/agent/location",
        headers=headers,
        json={
            "eventId": event_id,
            "deviceId": device["deviceId"],
            "recordedAt": _iso(),
            "latitude": 18.5,
            "longitude": 73.8,
            "accuracyMeters": 40,
            "source": "Satellite",
            "isApproximate": False,
        },
    )
    assert response.status_code == 200
    assert response.json()["status"] == "accepted"
