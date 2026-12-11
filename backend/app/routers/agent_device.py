"""Device-authenticated Windows Agent endpoints (/api/agent/v1)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Header, Request
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.models.agent import AgentDevice
from app.schemas.agent import (
    DeviceConfigResponse,
    DeviceInformationRequest,
    EventAcknowledgement,
    HeartbeatRequest,
    HeartbeatResponse,
    LocationUpdateRequest,
    RegistrationRequest,
    RegistrationResponse,
    RemotePolicyOut,
    DeviceCredentialGrant,
)
from app.services import agent_devices as svc
from app.services.rate_limit import (
    AGENT_ENROLL_PER_CLIENT,
    AGENT_ENROLL_PER_CODE,
    AGENT_LOCATION_PER_DEVICE,
    AGENT_HEARTBEAT_PER_DEVICE,
    client_key,
    enforce,
)

router = APIRouter(prefix="/api/agent/v1", tags=["agent-device"])


def get_current_device(
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> AgentDevice:
    return svc.authenticate_device(db, authorization)


@router.post("/enroll", response_model=RegistrationResponse, response_model_by_alias=True)
def enroll(
    body: RegistrationRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    enforce(
        AGENT_ENROLL_PER_CLIENT,
        client_key(request),
        "Too many registration attempts from this network.",
    )
    prefix = body.provisioning_code.replace("-", "").replace(" ", "").strip().upper()[:4]
    if prefix:
        enforce(
            AGENT_ENROLL_PER_CODE,
            f"code:{prefix}",
            "Too many registration attempts for this code.",
        )

    device, token, expires = svc.enroll_device(db, body.provisioning_code, body.device)
    return RegistrationResponse(
        server_device_id=device.server_device_id,
        credential=DeviceCredentialGrant(token=token, expires_at=expires),
    )


@router.post("/heartbeat", response_model=HeartbeatResponse, response_model_by_alias=True)
def heartbeat(
    body: HeartbeatRequest,
    device: AgentDevice = Depends(get_current_device),
    db: Session = Depends(get_db),
):
    enforce(
        AGENT_HEARTBEAT_PER_DEVICE,
        device.server_device_id,
        "Heartbeat rate limit exceeded.",
    )
    result = svc.process_heartbeat(
        db,
        device,
        client_device_id=body.device_id,
        sent_at=body.sent_at,
        agent_version=body.agent_version,
        pending_event_count=body.pending_event_count,
        location_status=body.location_status,
        consent_notice_version=body.consent_notice_version,
    )
    rotated = None
    if result["rotated_credential"]:
        rotated = DeviceCredentialGrant(
            token=result["rotated_credential"]["token"],
            expires_at=result["rotated_credential"]["expires_at"],
        )
    policy_raw = result["policy"]
    policy = RemotePolicyOut(**policy_raw) if policy_raw else None
    return HeartbeatResponse(
        server_time=result["server_time"],
        rotated_credential=rotated,
        policy=policy,
    )


@router.post("/device", response_model=EventAcknowledgement, response_model_by_alias=True)
def device_information(
    body: DeviceInformationRequest,
    device: AgentDevice = Depends(get_current_device),
    db: Session = Depends(get_db),
):
    svc.assert_device_owns_client_id(device, body.device.device_id)
    svc.validate_timestamp(body.device.collected_at, field_name="collectedAt")

    def apply() -> None:
        # Load asset for serial comparison when present.
        if device.asset_id and device.asset is None:
            _ = device.asset_id
        svc.apply_device_info(device, body.device)
        device.last_seen_at = svc.utcnow()

    status_value = svc.record_device_event(
        db,
        device,
        event_id=str(body.event_id),
        event_type="device_info",
        apply_fn=apply,
    )
    return EventAcknowledgement(event_id=str(body.event_id), status=status_value)


@router.post("/location", response_model=EventAcknowledgement, response_model_by_alias=True)
def location(
    body: LocationUpdateRequest,
    device: AgentDevice = Depends(get_current_device),
    db: Session = Depends(get_db),
):
    enforce(
        AGENT_LOCATION_PER_DEVICE,
        device.server_device_id,
        "Location upload rate limit exceeded.",
    )
    status_value = svc.accept_location(db, device, body)
    return EventAcknowledgement(event_id=str(body.event_id), status=status_value)


@router.get("/config", response_model=DeviceConfigResponse, response_model_by_alias=True)
def configuration(device: AgentDevice = Depends(get_current_device)):
    settings = get_settings()
    _ = device  # authenticated; config is currently global
    policy = RemotePolicyOut(
        location_reporting_enabled=settings.agent_location_reporting_enabled,
        location_mode=settings.agent_location_mode,
        periodic_interval_minutes=settings.agent_location_interval_minutes,
        heartbeat_interval_seconds=settings.agent_heartbeat_interval_minutes * 60,
    )
    return DeviceConfigResponse(
        location_interval_minutes=settings.agent_location_interval_minutes,
        heartbeat_interval_minutes=settings.agent_heartbeat_interval_minutes,
        location_reporting_enabled=settings.agent_location_reporting_enabled,
        policy=policy,
    )


# Friendly aliases matching the product brief (same handlers).
alias_router = APIRouter(prefix="/api/agent", tags=["agent-device-aliases"])


@alias_router.post("/heartbeat", response_model=HeartbeatResponse, response_model_by_alias=True)
def heartbeat_alias(
    body: HeartbeatRequest,
    device: AgentDevice = Depends(get_current_device),
    db: Session = Depends(get_db),
):
    return heartbeat(body, device, db)


@alias_router.post("/location", response_model=EventAcknowledgement, response_model_by_alias=True)
def location_alias(
    body: LocationUpdateRequest,
    device: AgentDevice = Depends(get_current_device),
    db: Session = Depends(get_db),
):
    return location(body, device, db)
