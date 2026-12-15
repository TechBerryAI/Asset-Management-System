"""Business logic for Windows Agent enrolment, heartbeat, location, and admin ops."""

from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import String, cast, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.core.config import get_settings
from app.core.security import hash_password, verify_password
from app.models.agent import (
    AgentDevice,
    AgentDeviceEvent,
    AgentDeviceLocation,
    AgentProvisioningCode,
)
from app.models.asset import Asset
from app.models.employee import Employee
from app.models.user import User
from app.schemas.agent import (
    CONSENT_ALLOWED,
    LOCATION_BLOCKED,
    DeviceAssociateRequest,
    DeviceInfoIn,
    LocationUpdateRequest,
    ProvisioningCodeCreate,
)
from app.services import audit
from app.services.locations import open_assignment, people_for_assignment

# Readable provisioning alphabet (no 0/O/1/I/L).
_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"

AGENT_DEVICE_ENROLLED = "AGENT_DEVICE_ENROLLED"
AGENT_DEVICE_REVOKED = "AGENT_DEVICE_REVOKED"
AGENT_DEVICE_DISABLED = "AGENT_DEVICE_DISABLED"
AGENT_DEVICE_ENABLED = "AGENT_DEVICE_ENABLED"
AGENT_DEVICE_DEREGISTERED = "AGENT_DEVICE_DEREGISTERED"
AGENT_DEVICE_DELETED = "AGENT_DEVICE_DELETED"
AGENT_DEVICE_ASSOCIATED = "AGENT_DEVICE_ASSOCIATED"
AGENT_PROVISIONING_CREATED = "AGENT_PROVISIONING_CREATED"
AGENT_PROVISIONING_REVOKED = "AGENT_PROVISIONING_REVOKED"
AGENT_LOCATION_VIEWED = "AGENT_LOCATION_VIEWED"
AGENT_LOCATION_HISTORY_VIEWED = "AGENT_LOCATION_HISTORY_VIEWED"
AGENT_LOCATION_CSV_EXPORTED = "AGENT_LOCATION_CSV_EXPORTED"

_ACTIVITY_META: dict[str, dict[str, str]] = {
    AGENT_DEVICE_ENROLLED: {
        "title": "Device registered",
        "description": "Device registered with AMS",
        "category": "registration",
        "severity": "success",
    },
    AGENT_DEVICE_REVOKED: {
        "title": "Credential revoked",
        "description": "Device credential revoked by administrator",
        "category": "credential",
        "severity": "error",
    },
    AGENT_DEVICE_DISABLED: {
        "title": "Device disabled",
        "description": "Device disabled by administrator",
        "category": "admin",
        "severity": "warning",
    },
    AGENT_DEVICE_ENABLED: {
        "title": "Device enabled",
        "description": "Device re-enabled by administrator",
        "category": "admin",
        "severity": "success",
    },
    AGENT_DEVICE_DEREGISTERED: {
        "title": "Device deregistered",
        "description": "Device deregistered; credential invalidated",
        "category": "registration",
        "severity": "neutral",
    },
    AGENT_DEVICE_DELETED: {
        "title": "Device deleted",
        "description": "Registered agent device permanently removed by administrator",
        "category": "registration",
        "severity": "error",
    },
    AGENT_DEVICE_ASSOCIATED: {
        "title": "Asset assignment changed",
        "description": "Asset association updated for this device",
        "category": "assignment",
        "severity": "info",
    },
    AGENT_PROVISIONING_CREATED: {
        "title": "Provisioning code issued",
        "description": "A provisioning code was issued for enrolment",
        "category": "credential",
        "severity": "info",
    },
    AGENT_PROVISIONING_REVOKED: {
        "title": "Provisioning code revoked",
        "description": "A provisioning code was revoked",
        "category": "credential",
        "severity": "warning",
    },
    AGENT_LOCATION_VIEWED: {
        "title": "Location viewed",
        "description": "Latest location viewed by administrator",
        "category": "location",
        "severity": "info",
    },
    AGENT_LOCATION_HISTORY_VIEWED: {
        "title": "Location history viewed",
        "description": "Location history viewed by administrator",
        "category": "location",
        "severity": "info",
    },
    AGENT_LOCATION_CSV_EXPORTED: {
        "title": "Location history exported",
        "description": "Location history exported to CSV",
        "category": "location",
        "severity": "info",
    },
}

# Back-compat alias used by older call sites / tests.
_ACTIVITY_DESCRIPTIONS = {
    key: meta["description"] for key, meta in _ACTIVITY_META.items()
}


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def ensure_aware(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


class AgentAuthError(Exception):
    """Raised for device credential failures. Response body is a top-level error envelope."""

    def __init__(self, code: str, message: str, http_status: int = status.HTTP_401_UNAUTHORIZED) -> None:
        self.code = code
        self.message = message
        self.http_status = http_status
        super().__init__(message)


def agent_error(code: str, message: str, http_status: int = status.HTTP_401_UNAUTHORIZED) -> AgentAuthError:
    return AgentAuthError(code, message, http_status)


def _normalize_serial(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = " ".join(value.split()).strip()
    return cleaned or None


def _hash_provisioning_code(code: str) -> str:
    settings = get_settings()
    digest = hmac.new(
        settings.secret_key.encode("utf-8"),
        code.strip().upper().encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return digest


def generate_provisioning_code_plaintext(length: int | None = None) -> str:
    settings = get_settings()
    size = length or settings.agent_provisioning_code_length
    raw = "".join(secrets.choice(_CODE_ALPHABET) for _ in range(size))
    # Group for human typing: ABCD-EFGH-IJKL
    groups = [raw[i : i + 4] for i in range(0, len(raw), 4)]
    return "-".join(groups)


def create_provisioning_code(
    db: Session,
    body: ProvisioningCodeCreate,
    admin: User,
) -> tuple[AgentProvisioningCode, str]:
    settings = get_settings()
    asset = db.query(Asset).filter(Asset.id == body.asset_id).first()
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found")

    hours = body.expires_in_hours or settings.agent_provisioning_code_ttl_hours
    plaintext = generate_provisioning_code_plaintext()
    compact = plaintext.replace("-", "")
    row = AgentProvisioningCode(
        asset_id=asset.id,
        code_hash=_hash_provisioning_code(compact),
        code_prefix=compact[:4],
        expires_at=utcnow() + timedelta(hours=hours),
        created_by_user_id=admin.id,
        created_by_email=admin.email,
        note=body.note,
    )
    db.add(row)
    audit.record_event(
        db,
        AGENT_PROVISIONING_CREATED,
        target=asset.asset_code,
        details={"asset_id": asset.id, "expires_in_hours": hours, "code_prefix": row.code_prefix},
    )
    db.commit()
    db.refresh(row)
    return row, plaintext


def revoke_provisioning_code(db: Session, public_id: str, admin: User) -> AgentProvisioningCode:
    row = (
        db.query(AgentProvisioningCode)
        .filter(AgentProvisioningCode.public_id == public_id)
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="Provisioning code not found")
    if row.revoked_at is not None:
        return row
    row.revoked_at = utcnow()
    audit.record_event(
        db,
        AGENT_PROVISIONING_REVOKED,
        target=str(row.asset_id),
        details={"public_id": public_id, "code_prefix": row.code_prefix},
        actor_email=admin.email,
    )
    db.commit()
    db.refresh(row)
    return row


def list_provisioning_codes(
    db: Session,
    *,
    asset_id: int | None = None,
    include_used: bool = True,
) -> list[AgentProvisioningCode]:
    query = db.query(AgentProvisioningCode).options(joinedload(AgentProvisioningCode.asset))
    if asset_id is not None:
        query = query.filter(AgentProvisioningCode.asset_id == asset_id)
    if not include_used:
        query = query.filter(
            AgentProvisioningCode.used_at.is_(None),
            AgentProvisioningCode.revoked_at.is_(None),
            AgentProvisioningCode.expires_at > utcnow(),
        )
    return query.order_by(AgentProvisioningCode.created_at.desc()).all()


def provisioning_status(row: AgentProvisioningCode) -> str:
    if row.revoked_at is not None:
        return "revoked"
    if row.used_at is not None:
        return "used"
    if ensure_aware(row.expires_at) <= utcnow():
        return "expired"
    return "active"


def _invalid_code_error() -> HTTPException:
    # Identical message for unknown / expired / used / revoked.
    return HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="Provisioning code is invalid or no longer available.",
    )


def _issue_device_credential(device: AgentDevice) -> tuple[str, datetime | None]:
    settings = get_settings()
    secret = secrets.token_urlsafe(32)
    token = f"{device.server_device_id}.{secret}"
    device.credential_hash = hash_password(token)
    expires: datetime | None = None
    if settings.agent_credential_ttl_days > 0:
        expires = utcnow() + timedelta(days=settings.agent_credential_ttl_days)
    device.credential_expires_at = expires
    return token, expires


def enroll_device(db: Session, provisioning_code: str, device: DeviceInfoIn) -> tuple[AgentDevice, str, datetime | None]:
    compact = provisioning_code.replace("-", "").replace(" ", "").strip().upper()
    if len(compact) < 6:
        raise _invalid_code_error()

    code_hash = _hash_provisioning_code(compact)
    row = (
        db.query(AgentProvisioningCode)
        .filter(AgentProvisioningCode.code_hash == code_hash)
        .with_for_update()
        .first()
    )
    if not row:
        raise _invalid_code_error()
    if row.revoked_at is not None or row.used_at is not None:
        raise _invalid_code_error()
    if ensure_aware(row.expires_at) <= utcnow():
        raise _invalid_code_error()

    existing = (
        db.query(AgentDevice)
        .filter(AgentDevice.client_device_id == device.device_id)
        .first()
    )
    if existing and existing.registration_status == "registered":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This device is already registered. Ask IT for a new provisioning code after revocation.",
        )

    asset = db.query(Asset).filter(Asset.id == row.asset_id).first()
    if not asset:
        raise _invalid_code_error()

    reported = _normalize_serial(device.serial_number)
    asset_serial = _normalize_serial(asset.serial_number)
    serial_match: bool | None = None
    if reported and asset_serial:
        serial_match = reported.casefold() == asset_serial.casefold()

    # Retire a previous active device on the same asset (reimage / replacement).
    previous = (
        db.query(AgentDevice)
        .filter(
            AgentDevice.asset_id == asset.id,
            AgentDevice.registration_status == "registered",
            AgentDevice.client_device_id != device.device_id,
        )
        .all()
    )
    for old in previous:
        old.registration_status = "deregistered"
        old.deregistered_at = utcnow()
        old.revoked_at = old.revoked_at or utcnow()

    if existing:
        agent_device = existing
        agent_device.asset_id = asset.id
        agent_device.hostname = device.hostname
        agent_device.manufacturer = device.manufacturer
        agent_device.model = device.model
        agent_device.reported_serial = reported
        agent_device.serial_matches_asset = serial_match
        agent_device.os_edition = device.os_edition
        agent_device.os_version = device.os_version
        agent_device.os_architecture = device.os_architecture
        agent_device.agent_version = device.agent_version
        agent_device.registration_status = "registered"
        agent_device.enrolled_at = utcnow()
        agent_device.revoked_at = None
        agent_device.disabled_at = None
        agent_device.deregistered_at = None
        agent_device.last_latitude = None
        agent_device.last_longitude = None
        agent_device.last_accuracy_meters = None
        agent_device.last_location_at = None
        agent_device.last_location_source = None
        agent_device.last_location_approximate = None
        agent_device.location_status = None
    else:
        agent_device = AgentDevice(
            client_device_id=device.device_id,
            asset_id=asset.id,
            hostname=device.hostname,
            manufacturer=device.manufacturer,
            model=device.model,
            reported_serial=reported,
            serial_matches_asset=serial_match,
            os_edition=device.os_edition,
            os_version=device.os_version,
            os_architecture=device.os_architecture,
            agent_version=device.agent_version,
            registration_status="registered",
            credential_hash="pending",
        )
        db.add(agent_device)
        db.flush()

    token, expires = _issue_device_credential(agent_device)
    row.used_at = utcnow()
    audit.record_event(
        db,
        AGENT_DEVICE_ENROLLED,
        target=agent_device.server_device_id,
        actor_email=None,
        details={
            "asset_id": asset.id,
            "asset_code": asset.asset_code,
            "hostname": device.hostname,
            "serial_matches_asset": serial_match,
        },
    )
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This device is already registered.",
        ) from exc
    db.refresh(agent_device)
    return agent_device, token, expires


def authenticate_device(db: Session, authorization: str | None) -> AgentDevice:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise AgentAuthError("credential_invalid", "Missing or invalid Authorization header.")
    token = authorization.split(" ", 1)[1].strip()
    if not token or " " in token or "." not in token:
        raise AgentAuthError("credential_invalid", "Device credential is invalid.")

    server_device_id, _, _secret = token.partition(".")
    if not server_device_id or not _secret:
        raise AgentAuthError("credential_invalid", "Device credential is invalid.")

    device = (
        db.query(AgentDevice)
        .filter(AgentDevice.server_device_id == server_device_id)
        .first()
    )
    if not device:
        raise AgentAuthError("credential_invalid", "Device credential is invalid.")

    if device.registration_status in {"revoked", "deregistered"}:
        raise AgentAuthError(
            "credential_revoked",
            "Device credential has been revoked.",
            http_status=410,
        )
    if device.registration_status == "disabled":
        raise AgentAuthError(
            "credential_revoked",
            "Device has been disabled.",
            http_status=403,
        )

    if device.credential_expires_at and ensure_aware(device.credential_expires_at) <= utcnow():
        raise AgentAuthError("credential_expired", "Device credential has expired.")

    if not verify_password(token, device.credential_hash):
        raise AgentAuthError("credential_invalid", "Device credential is invalid.")

    return device


def assert_device_owns_client_id(device: AgentDevice, client_device_id: str) -> None:
    if device.client_device_id != client_device_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="deviceId does not match the authenticated device.",
        )


def validate_timestamp(
    value: datetime,
    *,
    field_name: str,
    max_age_hours: int | None = None,
    allow_future_seconds: int = 300,
) -> datetime:
    aware = ensure_aware(value)
    now = utcnow()
    if aware > now + timedelta(seconds=allow_future_seconds):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"{field_name} is too far in the future.",
        )
    age_limit = max_age_hours
    if age_limit is None:
        age_limit = get_settings().agent_location_max_age_hours
    if aware < now - timedelta(hours=age_limit):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"{field_name} is too old.",
        )
    return aware


def apply_device_info(device: AgentDevice, info: DeviceInfoIn) -> None:
    device.hostname = info.hostname
    device.manufacturer = info.manufacturer
    device.model = info.model
    device.reported_serial = _normalize_serial(info.serial_number)
    device.os_edition = info.os_edition
    device.os_version = info.os_version
    device.os_architecture = info.os_architecture
    device.agent_version = info.agent_version
    if device.asset_id:
        asset = device.asset
        if asset is None:
            # Relationship may be unloaded; skip serial compare.
            pass
        else:
            asset_serial = _normalize_serial(asset.serial_number)
            reported = device.reported_serial
            if reported and asset_serial:
                device.serial_matches_asset = reported.casefold() == asset_serial.casefold()


def record_device_event(
    db: Session,
    device: AgentDevice,
    *,
    event_id: str,
    event_type: str,
    apply_fn,
) -> str:
    existing = (
        db.query(AgentDeviceEvent)
        .filter(AgentDeviceEvent.event_id == str(event_id))
        .first()
    )
    if existing:
        return "duplicate"
    apply_fn()
    db.add(
        AgentDeviceEvent(
            device_id=device.id,
            event_id=str(event_id),
            event_type=event_type,
        )
    )
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return "duplicate"
    return "accepted"


def process_heartbeat(
    db: Session,
    device: AgentDevice,
    *,
    client_device_id: str,
    sent_at: datetime,
    agent_version: str,
    pending_event_count: int,
    location_status: str,
    consent_notice_version: int | None,
) -> dict[str, Any]:
    settings = get_settings()
    assert_device_owns_client_id(device, client_device_id)
    validate_timestamp(
        sent_at,
        field_name="sentAt",
        max_age_hours=settings.agent_heartbeat_max_age_hours,
    )
    now = utcnow()
    device.last_seen_at = now
    device.last_heartbeat_at = now
    device.agent_version = agent_version
    device.pending_event_count = pending_event_count
    device.location_status = location_status
    device.consent_notice_version = consent_notice_version

    # Clear "current" coordinates when consent is withdrawn; history retained per policy.
    if location_status in {"denied", "notAuthorised", "disabled"}:
        device.last_latitude = None
        device.last_longitude = None
        device.last_accuracy_meters = None
        device.last_location_source = None
        device.last_location_approximate = None

    rotated = None
    if settings.agent_credential_rotate_on_heartbeat:
        token, expires = _issue_device_credential(device)
        rotated = {"token": token, "expires_at": expires}

    db.commit()
    db.refresh(device)

    policy = {
        "location_reporting_enabled": settings.agent_location_reporting_enabled,
        "location_mode": settings.agent_location_mode,
        "periodic_interval_minutes": settings.agent_location_interval_minutes,
        "heartbeat_interval_seconds": settings.agent_heartbeat_interval_minutes * 60,
    }
    return {
        "server_time": now,
        "rotated_credential": rotated,
        "policy": policy,
    }


def location_consent_ok(device: AgentDevice) -> bool:
    """Allow location unless consent/permission was explicitly withdrawn or denied.

    The Windows Agent only queues coordinates after employee consent and Windows
    Allowed access. Rejecting empty/unknown status caused a startup race: the
    first location upload arrived before heartbeat wrote location_status=allowed,
    AMS returned 409, and the agent never retried that event.
    """
    status = (device.location_status or "").strip()
    return status not in LOCATION_BLOCKED


def accept_location(
    db: Session,
    device: AgentDevice,
    body: LocationUpdateRequest,
) -> str:
    settings = get_settings()
    assert_device_owns_client_id(device, body.device_id)

    if not location_consent_ok(device):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Location updates are not accepted without employee consent and an allowed location status.",
        )
    if not settings.agent_location_reporting_enabled:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Location reporting is disabled by server policy.",
        )

    recorded = validate_timestamp(
        body.recorded_at,
        field_name="recordedAt",
        max_age_hours=settings.agent_location_max_age_hours,
    )

    existing = (
        db.query(AgentDeviceLocation)
        .filter(AgentDeviceLocation.event_id == str(body.event_id))
        .first()
    )
    if existing:
        return "duplicate"

    row = AgentDeviceLocation(
        device_id=device.id,
        event_id=str(body.event_id),
        recorded_at=recorded,
        latitude=body.latitude,
        longitude=body.longitude,
        accuracy_meters=body.accuracy_meters,
        source=body.source,
        is_approximate=body.is_approximate,
    )
    db.add(row)
    now = utcnow()
    device.last_seen_at = now
    device.last_location_at = recorded
    device.last_latitude = body.latitude
    device.last_longitude = body.longitude
    device.last_accuracy_meters = body.accuracy_meters
    device.last_location_source = body.source
    device.last_location_approximate = body.is_approximate
    # A successful consented upload means location is permitted for display.
    if (device.location_status or "") not in CONSENT_ALLOWED:
        device.location_status = "allowed"

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return "duplicate"

    purge_old_locations(db, device_id=device.id)
    return "accepted"


def purge_old_locations(db: Session, *, device_id: int | None = None) -> int:
    settings = get_settings()
    days = settings.agent_location_retention_days
    if days <= 0:
        return 0
    cutoff = utcnow() - timedelta(days=days)
    query = db.query(AgentDeviceLocation).filter(AgentDeviceLocation.recorded_at < cutoff)
    if device_id is not None:
        query = query.filter(AgentDeviceLocation.device_id == device_id)
    deleted = query.delete(synchronize_session=False)
    db.commit()
    return int(deleted or 0)


def presence_for(device: AgentDevice) -> str:
    settings = get_settings()
    seen = device.last_seen_at or device.last_heartbeat_at
    if seen is None:
        return "offline"
    age = utcnow() - ensure_aware(seen)
    online_after = timedelta(minutes=settings.agent_online_within_minutes)
    stale_after = timedelta(minutes=settings.agent_stale_after_minutes)
    if age <= online_after:
        return "online"
    if age <= stale_after:
        return "stale"
    return "offline"


def location_is_stale(device: AgentDevice) -> bool:
    if device.last_location_at is None:
        return False
    settings = get_settings()
    age = utcnow() - ensure_aware(device.last_location_at)
    return age > timedelta(minutes=settings.agent_location_stale_after_minutes)


def credential_status_for(device: AgentDevice) -> str:
    status_value = (device.registration_status or "").lower()
    if status_value in {"revoked", "deregistered"}:
        return "revoked"
    if status_value == "disabled":
        return "disabled"
    if device.credential_expires_at and ensure_aware(device.credential_expires_at) <= utcnow():
        return "expired"
    if status_value == "registered":
        return "valid"
    return "unknown"


def location_health_for(device: AgentDevice) -> str:
    """Separate from registration/presence/Windows permission; derived only from known state."""
    settings = get_settings()
    status_value = (device.registration_status or "").lower()
    if status_value in {"revoked", "deregistered"}:
        return "disabled_by_registration"
    if status_value == "disabled":
        return "disabled_by_admin"
    if not settings.agent_location_reporting_enabled:
        return "disabled_by_policy"
    loc = (device.location_status or "").strip()
    loc_norm = loc.casefold()
    if loc_norm in {"notauthorised", "not_authorized", "notauthorized", "blocked"}:
        return "consent_required"
    if loc_norm in {"denied", "disabled", "unavailable", "notdetermined", "not_determined"}:
        return "waiting_for_permission"
    has_coords = device.last_latitude is not None and device.last_longitude is not None
    if not has_coords:
        return "no_location_received"
    if location_is_stale(device):
        return "stale"
    return "reporting"


def location_empty_reason_for(device: AgentDevice) -> str | None:
    """Human-readable reason when no map coordinates exist. None when coords are present."""
    has_coords = device.last_latitude is not None and device.last_longitude is not None
    if has_coords:
        return None
    health = location_health_for(device)
    messages = {
        "disabled_by_registration": "Device registration has been revoked or deregistered.",
        "disabled_by_admin": "Device is disabled by an administrator.",
        "disabled_by_policy": "Location reporting is disabled by AMS policy.",
        "consent_required": "Employee consent is required before location can be reported.",
        "waiting_for_permission": "Windows location permission is unavailable or denied.",
        "no_location_received": "No location has been received yet.",
        "stale": "No location has been received yet.",
        "reporting": "No location has been received yet.",
    }
    if presence_for(device) == "offline" and health == "no_location_received":
        return "Device is offline. No location has been received yet."
    return messages.get(health, "No location has been received yet.")


def policy_snapshot() -> dict[str, Any]:
    settings = get_settings()
    return {
        "location_reporting_enabled": settings.agent_location_reporting_enabled,
        "location_mode": settings.agent_location_mode,
        "location_interval_minutes": settings.agent_location_interval_minutes,
        "heartbeat_interval_minutes": settings.agent_heartbeat_interval_minutes,
    }


def assigned_employee(db: Session, asset_id: int | None) -> Employee | None:
    if asset_id is None:
        return None
    asn = open_assignment(db, asset_id)
    people = people_for_assignment(asn)
    return people[0] if people else None


def device_list_payload(db: Session, device: AgentDevice) -> dict[str, Any]:
    asset = device.asset
    employee = assigned_employee(db, device.asset_id)
    has_coords = device.last_latitude is not None and device.last_longitude is not None
    return {
        "server_device_id": device.server_device_id,
        "client_device_id": device.client_device_id,
        "hostname": device.hostname,
        "asset_id": device.asset_id,
        "asset_code": asset.asset_code if asset else None,
        "employee_id": employee.id if employee else None,
        "employee_name": employee.name if employee else None,
        "registration_status": device.registration_status,
        "agent_version": device.agent_version,
        "last_heartbeat_at": device.last_heartbeat_at,
        "last_seen_at": device.last_seen_at,
        "last_location_at": device.last_location_at if has_coords else None,
        "location_status": device.location_status,
        "last_latitude": device.last_latitude if has_coords else None,
        "last_longitude": device.last_longitude if has_coords else None,
        "last_accuracy_meters": device.last_accuracy_meters if has_coords else None,
        "last_location_source": device.last_location_source if has_coords else None,
        "last_location_approximate": device.last_location_approximate if has_coords else None,
        "location_is_stale": location_is_stale(device) if has_coords else False,
        "presence": presence_for(device),
        "serial_matches_asset": device.serial_matches_asset,
        "enrolled_at": device.enrolled_at,
        "location_health": location_health_for(device),
    }


def device_detail_payload(db: Session, device: AgentDevice) -> dict[str, Any]:
    base = device_list_payload(db, device)
    asset = device.asset
    employee = assigned_employee(db, device.asset_id)
    asset_type_name = None
    asset_status = None
    if asset is not None:
        asset_status = asset.status
        atype = getattr(asset, "asset_type", None)
        if atype is not None:
            asset_type_name = atype.name
    assignment_status = None
    if device.asset_id is None:
        assignment_status = "unlinked"
    elif employee is not None:
        assignment_status = "assigned"
    elif asset_status == "ASSIGNED":
        assignment_status = "assigned_no_employee"
    else:
        assignment_status = "linked_unassigned"

    base.update(
        {
            "manufacturer": device.manufacturer,
            "model": device.model,
            "reported_serial": device.reported_serial,
            "os_edition": device.os_edition,
            "os_version": device.os_version,
            "os_architecture": device.os_architecture,
            "consent_notice_version": device.consent_notice_version,
            "pending_event_count": device.pending_event_count,
            "revoked_at": device.revoked_at,
            "disabled_at": device.disabled_at,
            "deregistered_at": device.deregistered_at,
            "credential_expires_at": device.credential_expires_at,
            "asset_type_name": asset_type_name,
            "asset_status": asset_status,
            "employee_code": employee.employee_code if employee else None,
            "employee_department": employee.department if employee else None,
            "assignment_status": assignment_status,
            "location_empty_reason": location_empty_reason_for(device),
            "policy": policy_snapshot(),
            "credential_status": credential_status_for(device),
        }
    )
    return base


def list_devices(
    db: Session,
    *,
    q: str | None = None,
    asset_id: int | None = None,
    employee_id: int | None = None,
    status_filter: str | None = None,
) -> list[AgentDevice]:
    query = db.query(AgentDevice).options(
        joinedload(AgentDevice.asset).joinedload(Asset.asset_type)
    )
    if asset_id is not None:
        query = query.filter(AgentDevice.asset_id == asset_id)
    if status_filter:
        query = query.filter(AgentDevice.registration_status == status_filter)
    if q:
        like = f"%{q}%"
        query = query.outerjoin(Asset, Asset.id == AgentDevice.asset_id).filter(
            or_(
                AgentDevice.hostname.ilike(like),
                AgentDevice.client_device_id.ilike(like),
                AgentDevice.server_device_id.ilike(like),
                AgentDevice.agent_version.ilike(like),
                Asset.asset_code.ilike(like),
            )
        )
    devices = query.order_by(AgentDevice.hostname.asc()).all()
    if employee_id is not None:
        filtered: list[AgentDevice] = []
        for device in devices:
            emp = assigned_employee(db, device.asset_id)
            if emp and emp.id == employee_id:
                filtered.append(device)
        return filtered
    return devices


def get_device_or_404(db: Session, server_device_id: str) -> AgentDevice:
    device = (
        db.query(AgentDevice)
        .options(joinedload(AgentDevice.asset).joinedload(Asset.asset_type))
        .filter(AgentDevice.server_device_id == server_device_id)
        .first()
    )
    if not device:
        raise HTTPException(status_code=404, detail="Device not found")
    return device


def associate_device(
    db: Session,
    device: AgentDevice,
    body: DeviceAssociateRequest,
    admin: User,
) -> AgentDevice:
    if body.asset_id is None:
        device.asset_id = None
        device.serial_matches_asset = None
    else:
        asset = db.query(Asset).filter(Asset.id == body.asset_id).first()
        if not asset:
            raise HTTPException(status_code=404, detail="Asset not found")
        # One active registered device per asset.
        conflict = (
            db.query(AgentDevice)
            .filter(
                AgentDevice.asset_id == asset.id,
                AgentDevice.registration_status == "registered",
                AgentDevice.id != device.id,
            )
            .first()
        )
        if conflict:
            raise HTTPException(
                status_code=400,
                detail="Another registered agent is already linked to this asset. Revoke or reassign it first.",
            )
        device.asset_id = asset.id
        asset_serial = _normalize_serial(asset.serial_number)
        reported = _normalize_serial(device.reported_serial)
        if reported and asset_serial:
            device.serial_matches_asset = reported.casefold() == asset_serial.casefold()
        else:
            device.serial_matches_asset = None

    audit.record_event(
        db,
        AGENT_DEVICE_ASSOCIATED,
        target=device.server_device_id,
        actor_email=admin.email,
        details={"asset_id": device.asset_id},
    )
    db.commit()
    db.refresh(device)
    return device


def revoke_device(db: Session, device: AgentDevice, admin: User) -> AgentDevice:
    if device.registration_status == "revoked":
        raise HTTPException(status_code=400, detail="Device credential is already revoked")
    if device.registration_status == "deregistered":
        raise HTTPException(status_code=400, detail="Device is deregistered; credential is already invalid")
    device.registration_status = "revoked"
    device.revoked_at = utcnow()
    # Invalidate credential by rotating hash to a non-usable value.
    device.credential_hash = hash_password(secrets.token_urlsafe(32))
    audit.record_event(
        db,
        AGENT_DEVICE_REVOKED,
        target=device.server_device_id,
        actor_email=admin.email,
        details={"hostname": device.hostname, "asset_id": device.asset_id},
    )
    db.commit()
    db.refresh(device)
    return device


def disable_device(db: Session, device: AgentDevice, admin: User) -> AgentDevice:
    if device.registration_status == "disabled":
        raise HTTPException(status_code=400, detail="Device is already disabled")
    if device.registration_status in {"revoked", "deregistered"}:
        raise HTTPException(
            status_code=400,
            detail=f"Cannot disable a {device.registration_status} device",
        )
    device.registration_status = "disabled"
    device.disabled_at = utcnow()
    audit.record_event(
        db,
        AGENT_DEVICE_DISABLED,
        target=device.server_device_id,
        actor_email=admin.email,
        details={"hostname": device.hostname},
    )
    db.commit()
    db.refresh(device)
    return device


def enable_device(db: Session, device: AgentDevice, admin: User) -> AgentDevice:
    """Re-enable a disabled device. Credential was not rotated on disable, so it remains valid."""
    if device.registration_status != "disabled":
        raise HTTPException(
            status_code=400,
            detail="Only a disabled device can be enabled. Revoked or deregistered devices require re-enrolment.",
        )
    device.registration_status = "registered"
    device.disabled_at = None
    audit.record_event(
        db,
        AGENT_DEVICE_ENABLED,
        target=device.server_device_id,
        actor_email=admin.email,
        details={"hostname": device.hostname},
    )
    db.commit()
    db.refresh(device)
    return device


def deregister_device(db: Session, device: AgentDevice, admin: User) -> AgentDevice:
    if device.registration_status == "deregistered":
        raise HTTPException(status_code=400, detail="Device is already deregistered")
    device.registration_status = "deregistered"
    device.deregistered_at = utcnow()
    device.revoked_at = device.revoked_at or utcnow()
    device.credential_hash = hash_password(secrets.token_urlsafe(32))
    audit.record_event(
        db,
        AGENT_DEVICE_DEREGISTERED,
        target=device.server_device_id,
        actor_email=admin.email,
        details={"hostname": device.hostname, "asset_id": device.asset_id},
    )
    db.commit()
    db.refresh(device)
    return device


def delete_device(db: Session, device: AgentDevice, admin: User) -> None:
    """Permanently remove a registered agent device from the database.

    Deletes location history and device event ledger rows first, then the
    ``agent_devices`` row. This is not a soft deregister — the record cannot
    be restored; the agent must enroll again with a new provisioning code.
    """
    device_pk = device.id
    server_id = device.server_device_id
    hostname = device.hostname
    asset_id = device.asset_id
    locations_deleted = (
        db.query(AgentDeviceLocation)
        .filter(AgentDeviceLocation.device_id == device_pk)
        .delete(synchronize_session=False)
    )
    events_deleted = (
        db.query(AgentDeviceEvent)
        .filter(AgentDeviceEvent.device_id == device_pk)
        .delete(synchronize_session=False)
    )
    audit.record_event(
        db,
        AGENT_DEVICE_DELETED,
        target=server_id,
        actor_email=admin.email,
        details={
            "hostname": hostname,
            "asset_id": asset_id,
            "locations_deleted": locations_deleted,
            "events_deleted": events_deleted,
            "permanent": True,
        },
    )
    db.delete(device)
    db.commit()


def _location_history_query(
    db: Session,
    device: AgentDevice,
    *,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    q: str | None = None,
):
    query = db.query(AgentDeviceLocation).filter(AgentDeviceLocation.device_id == device.id)
    if date_from is not None:
        query = query.filter(AgentDeviceLocation.recorded_at >= ensure_aware(date_from))
    if date_to is not None:
        query = query.filter(AgentDeviceLocation.recorded_at <= ensure_aware(date_to))
    if q:
        like = f"%{q.strip()}%"
        query = query.filter(
            or_(
                AgentDeviceLocation.source.ilike(like),
                cast(AgentDeviceLocation.event_id, String).ilike(like),
            )
        )
    return query


def location_history(
    db: Session,
    device: AgentDevice,
    *,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    limit: int = 200,
    offset: int = 0,
    q: str | None = None,
) -> tuple[list[AgentDeviceLocation], int]:
    query = _location_history_query(db, device, date_from=date_from, date_to=date_to, q=q)
    total = query.count()
    rows = (
        query.order_by(AgentDeviceLocation.recorded_at.desc())
        .offset(max(offset, 0))
        .limit(min(limit, 1000))
        .all()
    )
    return rows, total


def location_history_csv_rows(
    db: Session,
    device: AgentDevice,
    *,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    q: str | None = None,
    limit: int = 5000,
) -> list[AgentDeviceLocation]:
    query = _location_history_query(db, device, date_from=date_from, date_to=date_to, q=q)
    return (
        query.order_by(AgentDeviceLocation.recorded_at.desc())
        .limit(min(limit, 10000))
        .all()
    )


_HISTORY_VIEW_DEDUPE = timedelta(minutes=10)

# Events shown on the simplified device detail "Recent device events" list.
MEANINGFUL_ACTIVITY_ACTIONS = frozenset(
    {
        AGENT_DEVICE_ENROLLED,
        AGENT_DEVICE_REVOKED,
        AGENT_DEVICE_DISABLED,
        AGENT_DEVICE_ENABLED,
        AGENT_DEVICE_DEREGISTERED,
        AGENT_DEVICE_ASSOCIATED,
        AGENT_PROVISIONING_CREATED,
        AGENT_PROVISIONING_REVOKED,
    }
)

# Never treat these as meaningful device lifecycle events.
NOISY_ACTIVITY_ACTIONS = frozenset(
    {
        AGENT_LOCATION_VIEWED,
        AGENT_LOCATION_HISTORY_VIEWED,
        AGENT_LOCATION_CSV_EXPORTED,
    }
)


def _recent_audit_exists(
    db: Session,
    *,
    action: str,
    target: str,
    actor_email: str | None,
    within: timedelta,
) -> bool:
    from app.models.audit import AuditEvent

    cutoff = utcnow() - within
    query = db.query(AuditEvent.id).filter(
        AuditEvent.action == action,
        AuditEvent.target == target,
        AuditEvent.created_at >= cutoff,
    )
    if actor_email:
        query = query.filter(AuditEvent.actor_email == actor_email)
    return query.first() is not None


def record_location_history_viewed(
    db: Session,
    device: AgentDevice,
    admin: User,
    *,
    details: dict[str, Any] | None = None,
) -> bool:
    """Record history viewed once per admin+device within 10 minutes. Returns True if written."""
    if _recent_audit_exists(
        db,
        action=AGENT_LOCATION_HISTORY_VIEWED,
        target=device.server_device_id,
        actor_email=admin.email,
        within=_HISTORY_VIEW_DEDUPE,
    ):
        return False
    audit.record_event(
        db,
        AGENT_LOCATION_HISTORY_VIEWED,
        target=device.server_device_id,
        actor_email=admin.email,
        details=details,
        commit=True,
    )
    return True


def record_location_viewed(db: Session, device: AgentDevice, admin: User) -> bool:
    if _recent_audit_exists(
        db,
        action=AGENT_LOCATION_VIEWED,
        target=device.server_device_id,
        actor_email=admin.email,
        within=_HISTORY_VIEW_DEDUPE,
    ):
        return False
    audit.record_event(
        db,
        AGENT_LOCATION_VIEWED,
        target=device.server_device_id,
        actor_email=admin.email,
        details={"hostname": device.hostname},
        commit=True,
    )
    return True


def _activity_meta_for(action: str) -> dict[str, str]:
    meta = _ACTIVITY_META.get(action)
    if meta:
        return meta
    return {
        "title": action.replace("_", " ").title(),
        "description": action.replace("_", " ").title(),
        "category": "information",
        "severity": "info",
    }


def device_activity(
    db: Session,
    device: AgentDevice,
    *,
    limit: int = 15,
    offset: int = 0,
    q: str | None = None,
    category: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    meaningful_only: bool = False,
) -> tuple[list[dict[str, Any]], int]:
    from app.models.audit import AuditEvent

    query = db.query(AuditEvent).filter(AuditEvent.target == device.server_device_id)
    if date_from is not None:
        query = query.filter(AuditEvent.created_at >= ensure_aware(date_from))
    if date_to is not None:
        query = query.filter(AuditEvent.created_at <= ensure_aware(date_to))
    if q:
        like = f"%{q.strip()}%"
        query = query.filter(
            or_(
                AuditEvent.action.ilike(like),
                AuditEvent.actor_email.ilike(like),
            )
        )
    if meaningful_only:
        query = query.filter(AuditEvent.action.in_(sorted(MEANINGFUL_ACTIVITY_ACTIONS)))
    else:
        query = query.filter(~AuditEvent.action.in_(sorted(NOISY_ACTIVITY_ACTIONS)))

    # Category is derived in Python; for small device histories filter after fetch of ids
    # when category is set, otherwise paginate in SQL.
    if category:
        rows_all = query.order_by(AuditEvent.created_at.desc()).limit(2000).all()
        filtered = [
            row
            for row in rows_all
            if _activity_meta_for(row.action)["category"] == category.strip().lower()
        ]
        total = len(filtered)
        rows = filtered[max(offset, 0) : max(offset, 0) + min(limit, 100)]
    else:
        total = query.count()
        rows = (
            query.order_by(AuditEvent.created_at.desc())
            .offset(max(offset, 0))
            .limit(min(limit, 100))
            .all()
        )

    items: list[dict[str, Any]] = []
    for row in rows:
        details = None
        if isinstance(row.details, dict):
            details = {
                k: v
                for k, v in row.details.items()
                if k.casefold()
                not in {
                    "password",
                    "token",
                    "credential",
                    "secret",
                    "code",
                    "provisioning_code",
                    "authorization",
                }
            }
        meta = _activity_meta_for(row.action)
        # Text search against title/description when q was provided against action/details.
        items.append(
            {
                "id": row.id,
                "action": row.action,
                "created_at": row.created_at,
                "actor_email": row.actor_email,
                "target": row.target,
                "result": "recorded",
                "title": meta["title"],
                "description": meta["description"],
                "category": meta["category"],
                "severity": meta["severity"],
                "details": details,
            }
        )
    return items, total
