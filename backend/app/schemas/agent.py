"""Pydantic schemas for Windows Agent device and admin APIs.

Device-facing payloads use camelCase aliases to match the Windows Agent contract.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


def _to_camel(name: str) -> str:
    parts = name.split("_")
    return parts[0] + "".join(p.capitalize() for p in parts[1:])


class CamelModel(BaseModel):
    model_config = ConfigDict(
        alias_generator=_to_camel,
        populate_by_name=True,
        from_attributes=True,
        ser_json_by_alias=True,
    )


# --- Device-facing (Windows Agent) -----------------------------------------

LOCATION_STATUSES = frozenset(
    {"notAuthorised", "unknown", "allowed", "denied", "disabled", "unavailable"}
)
# Canonical storage values. The Windows Agent sends lower-case wire names
# (satellite/wifi/cellular); admin tooling may still send PascalCase.
LOCATION_SOURCES_CANONICAL = frozenset({"Satellite", "WiFi", "Cellular", "Unknown"})
# IP / obfuscated / unknown-as-IP are never accepted for inventory maps.
LOCATION_SOURCES_REJECTED = frozenset(
    {
        "IpAddress",
        "ip",
        "IP",
        "ipaddress",
        "Obfuscated",
        "obfuscated",
    }
)
_LOCATION_SOURCE_ALIASES = {
    "satellite": "Satellite",
    "wifi": "WiFi",
    "wi-fi": "WiFi",
    "cellular": "Cellular",
    "unknown": "Unknown",
}
# Back-compat for older validators / docs that listed the full Windows enum.
LOCATION_SOURCES = LOCATION_SOURCES_CANONICAL | frozenset(
    {"Satellite", "WiFi", "Cellular", "Unknown", "satellite", "wifi", "cellular", "unknown"}
)
CONSENT_ALLOWED = frozenset({"allowed", "granted"})
# Only these statuses mean the employee withdrew consent or Windows blocks collection.
# "unknown"/empty is common before the first heartbeat finishes; the agent already
# gates uploads behind consent + Windows Allowed, so the server must not 409 those.
LOCATION_BLOCKED = frozenset({"denied", "notAuthorised", "disabled"})


def normalize_location_source(value: str) -> str:
    """Map agent/admin wire values to canonical storage names; reject IP-based sources."""
    raw = (value or "").strip()
    if not raw:
        raise ValueError("source is required")
    if raw in LOCATION_SOURCES_REJECTED or raw.casefold() in {
        s.casefold() for s in LOCATION_SOURCES_REJECTED
    }:
        raise ValueError(
            "IP-based or obfuscated location sources are not accepted; "
            "only Satellite, WiFi, or Cellular readings may be stored"
        )
    if raw in LOCATION_SOURCES_CANONICAL:
        return raw
    aliased = _LOCATION_SOURCE_ALIASES.get(raw.casefold())
    if aliased is not None:
        return aliased
    raise ValueError("source must be Satellite, WiFi, Cellular, or Unknown")


class DeviceInfoIn(CamelModel):
    device_id: str = Field(..., min_length=1, max_length=64)
    hostname: str = Field(..., min_length=1, max_length=255)
    manufacturer: str | None = Field(None, max_length=255)
    model: str | None = Field(None, max_length=255)
    serial_number: str | None = Field(None, max_length=100)
    os_edition: str = Field(..., min_length=1, max_length=100)
    os_version: str = Field(..., min_length=1, max_length=100)
    os_architecture: str = Field(..., min_length=1, max_length=50)
    agent_version: str = Field(..., min_length=1, max_length=50)
    collected_at: datetime


class RegistrationRequest(CamelModel):
    provisioning_code: str = Field(..., min_length=6, max_length=128)
    device: DeviceInfoIn


class DeviceCredentialGrant(CamelModel):
    token: str
    expires_at: datetime | None = None


class RegistrationResponse(CamelModel):
    server_device_id: str
    credential: DeviceCredentialGrant


class HeartbeatRequest(CamelModel):
    device_id: str = Field(..., min_length=1, max_length=64)
    sent_at: datetime
    agent_version: str = Field(..., min_length=1, max_length=50)
    pending_event_count: int = Field(..., ge=0)
    location_status: str
    consent_notice_version: int | None = None

    @field_validator("location_status")
    @classmethod
    def validate_location_status(cls, value: str) -> str:
        if value not in LOCATION_STATUSES:
            raise ValueError(
                "locationStatus must be one of: "
                + ", ".join(sorted(LOCATION_STATUSES))
            )
        return value


class RemotePolicyOut(CamelModel):
    location_reporting_enabled: bool | None = None
    location_mode: str | None = None
    periodic_interval_minutes: int | None = None
    realtime_min_interval_seconds: int | None = None
    realtime_max_interval_seconds: int | None = None
    heartbeat_interval_seconds: int | None = None


class HeartbeatResponse(CamelModel):
    server_time: datetime
    rotated_credential: DeviceCredentialGrant | None = None
    policy: RemotePolicyOut | None = None


class DeviceInformationRequest(CamelModel):
    event_id: str
    device: DeviceInfoIn


class LocationUpdateRequest(CamelModel):
    event_id: str
    device_id: str = Field(..., min_length=1, max_length=64)
    recorded_at: datetime
    latitude: float
    longitude: float
    accuracy_meters: float | None = Field(None, ge=0)
    source: str = "Unknown"
    is_approximate: bool = False

    @field_validator("latitude")
    @classmethod
    def validate_latitude(cls, value: float) -> float:
        if value < -90 or value > 90:
            raise ValueError("latitude must be between -90 and 90")
        return value

    @field_validator("longitude")
    @classmethod
    def validate_longitude(cls, value: float) -> float:
        if value < -180 or value > 180:
            raise ValueError("longitude must be between -180 and 180")
        return value

    @field_validator("source")
    @classmethod
    def validate_source(cls, value: str) -> str:
        return normalize_location_source(value)

    @model_validator(mode="after")
    def reject_null_island_and_ip_approximate(self) -> LocationUpdateRequest:
        if abs(self.latitude) < 1e-9 and abs(self.longitude) < 1e-9:
            raise ValueError("coordinates (0,0) are not accepted")
        # Never treat coarse / IP-assisted approximations as authoritative GPS.
        if self.is_approximate and self.source == "Unknown":
            raise ValueError(
                "approximate Unknown locations are not accepted; "
                "report an unavailable reading instead of fabricating coordinates"
            )
        return self


class EventAcknowledgement(CamelModel):
    event_id: str
    status: Literal["accepted", "duplicate"]


class DeviceConfigResponse(CamelModel):
    location_interval_minutes: int | None = None
    heartbeat_interval_minutes: int | None = None
    location_reporting_enabled: bool | None = None
    policy: RemotePolicyOut | None = None


class ApiErrorBody(BaseModel):
    code: str
    message: str | None = None


class ApiErrorEnvelope(BaseModel):
    error: ApiErrorBody


# --- Admin (snake_case JSON, AMS web conventions) --------------------------

class ProvisioningCodeCreate(BaseModel):
    asset_id: int
    expires_in_hours: int | None = Field(None, ge=1, le=168)
    note: str | None = Field(None, max_length=255)


class ProvisioningCodeOut(BaseModel):
    id: int
    public_id: str
    asset_id: int
    asset_code: str | None = None
    # Present only once, immediately after creation.
    code: str | None = None
    code_prefix: str
    expires_at: datetime
    used_at: datetime | None = None
    revoked_at: datetime | None = None
    created_by_email: str | None = None
    note: str | None = None
    created_at: datetime
    status: str

    model_config = ConfigDict(from_attributes=True)


class DeviceAssociateRequest(BaseModel):
    asset_id: int | None = None


class AgentLocationPoint(BaseModel):
    event_id: str
    latitude: float
    longitude: float
    accuracy_meters: float | None = None
    source: str
    is_approximate: bool
    recorded_at: datetime
    received_at: datetime
    is_stale: bool = False


class AgentDeviceListItem(BaseModel):
    server_device_id: str
    client_device_id: str
    hostname: str
    asset_id: int | None = None
    asset_code: str | None = None
    employee_id: int | None = None
    employee_name: str | None = None
    registration_status: str
    agent_version: str | None = None
    last_heartbeat_at: datetime | None = None
    last_seen_at: datetime | None = None
    last_location_at: datetime | None = None
    location_status: str | None = None
    last_latitude: float | None = None
    last_longitude: float | None = None
    last_accuracy_meters: float | None = None
    last_location_source: str | None = None
    last_location_approximate: bool | None = None
    location_is_stale: bool = False
    presence: Literal["online", "offline", "stale"]
    serial_matches_asset: bool | None = None
    enrolled_at: datetime
    location_health: str | None = None


class AgentPolicySnapshot(BaseModel):
    location_reporting_enabled: bool
    location_mode: str
    location_interval_minutes: int
    heartbeat_interval_minutes: int


class AgentDeviceDetail(AgentDeviceListItem):
    manufacturer: str | None = None
    model: str | None = None
    reported_serial: str | None = None
    os_edition: str | None = None
    os_version: str | None = None
    os_architecture: str | None = None
    consent_notice_version: int | None = None
    pending_event_count: int | None = None
    revoked_at: datetime | None = None
    disabled_at: datetime | None = None
    deregistered_at: datetime | None = None
    credential_expires_at: datetime | None = None
    asset_type_name: str | None = None
    asset_status: str | None = None
    employee_code: str | None = None
    employee_department: str | None = None
    assignment_status: str | None = None
    location_empty_reason: str | None = None
    policy: AgentPolicySnapshot | None = None
    credential_status: str | None = None


class AgentActivityEvent(BaseModel):
    id: int
    action: str
    created_at: datetime
    actor_email: str | None = None
    target: str | None = None
    result: str = "recorded"
    description: str
    details: dict | None = None
    category: str = "information"
    severity: str = "info"
    title: str | None = None


class AgentActivityPage(BaseModel):
    items: list[AgentActivityEvent]
    total: int
    limit: int
    offset: int


class AgentLocationHistoryPage(BaseModel):
    items: list[AgentLocationPoint]
    total: int
    limit: int
    offset: int


class ReverseGeocodeOut(BaseModel):
    lat: float
    lng: float
    address: str
    place_name: str | None = None
    maps_url: str = ""
