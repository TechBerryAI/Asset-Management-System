"""Windows Agent device tracking: provisioning, devices, location history."""

from __future__ import annotations

from datetime import datetime
from uuid import uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class AgentProvisioningCode(Base):
    __tablename__ = "agent_provisioning_codes"
    __table_args__ = (
        Index("ix_agent_provisioning_codes_asset_id", "asset_id"),
        Index("ix_agent_provisioning_codes_expires_at", "expires_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # Public identifier for admin revoke URLs (not the secret code).
    public_id: Mapped[str] = mapped_column(
        String(36), unique=True, nullable=False, default=lambda: str(uuid4()), index=True
    )
    asset_id: Mapped[int] = mapped_column(ForeignKey("assets.id", ondelete="CASCADE"), nullable=False)
    code_hash: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    # Short prefix for rate-limit keys only; never enough to reconstruct the code.
    code_prefix: Mapped[str] = mapped_column(String(8), nullable=False, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_by_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    note: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    asset = relationship("Asset")
    created_by = relationship("User")


class AgentDevice(Base):
    __tablename__ = "agent_devices"
    __table_args__ = (
        UniqueConstraint("client_device_id", name="uq_agent_devices_client_device_id"),
        Index("ix_agent_devices_asset_id", "asset_id"),
        Index("ix_agent_devices_last_seen_at", "last_seen_at"),
        Index("ix_agent_devices_registration_status", "registration_status"),
        CheckConstraint(
            "registration_status IN ("
            "'registered', 'revoked', 'disabled', 'deregistered')",
            name="ck_agent_devices_registration_status",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # Opaque id returned to the agent as serverDeviceId.
    server_device_id: Mapped[str] = mapped_column(
        String(36), unique=True, nullable=False, default=lambda: str(uuid4()), index=True
    )
    # GUID generated and stored by the Windows Agent.
    client_device_id: Mapped[str] = mapped_column(String(64), nullable=False)
    asset_id: Mapped[int | None] = mapped_column(
        ForeignKey("assets.id", ondelete="SET NULL"), nullable=True
    )
    hostname: Mapped[str] = mapped_column(String(255), nullable=False)
    manufacturer: Mapped[str | None] = mapped_column(String(255), nullable=True)
    model: Mapped[str | None] = mapped_column(String(255), nullable=True)
    reported_serial: Mapped[str | None] = mapped_column(String(100), nullable=True)
    serial_matches_asset: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    os_edition: Mapped[str | None] = mapped_column(String(100), nullable=True)
    os_version: Mapped[str | None] = mapped_column(String(100), nullable=True)
    os_architecture: Mapped[str | None] = mapped_column(String(50), nullable=True)
    agent_version: Mapped[str | None] = mapped_column(String(50), nullable=True)
    credential_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    credential_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    registration_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="registered", server_default="registered"
    )
    enrolled_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_location_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Agent-reported Windows/employee location consent state.
    location_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    consent_notice_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    pending_event_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Latest accepted coordinates (denormalized for list views). Never invented.
    last_latitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    last_longitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    last_accuracy_meters: Mapped[float | None] = mapped_column(Float, nullable=True)
    last_location_source: Mapped[str | None] = mapped_column(String(32), nullable=True)
    last_location_approximate: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    disabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    deregistered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    asset = relationship("Asset")
    locations = relationship(
        "AgentDeviceLocation",
        back_populates="device",
        cascade="all, delete-orphan",
        order_by="desc(AgentDeviceLocation.recorded_at)",
    )
    events = relationship(
        "AgentDeviceEvent",
        back_populates="device",
        cascade="all, delete-orphan",
    )


class AgentDeviceLocation(Base):
    __tablename__ = "agent_device_locations"
    __table_args__ = (
        UniqueConstraint("event_id", name="uq_agent_device_locations_event_id"),
        Index("ix_agent_device_locations_device_recorded", "device_id", "recorded_at"),
        CheckConstraint("latitude >= -90 AND latitude <= 90", name="ck_agent_locations_latitude"),
        CheckConstraint("longitude >= -180 AND longitude <= 180", name="ck_agent_locations_longitude"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    device_id: Mapped[int] = mapped_column(
        ForeignKey("agent_devices.id", ondelete="CASCADE"), nullable=False, index=True
    )
    event_id: Mapped[str] = mapped_column(UUID(as_uuid=False), nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    latitude: Mapped[float] = mapped_column(Float, nullable=False)
    longitude: Mapped[float] = mapped_column(Float, nullable=False)
    accuracy_meters: Mapped[float | None] = mapped_column(Float, nullable=True)
    source: Mapped[str] = mapped_column(String(32), nullable=False, server_default="Unknown")
    is_approximate: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    device = relationship("AgentDevice", back_populates="locations")


class AgentDeviceEvent(Base):
    """Deduplication ledger for device-info (and similar) at-least-once uploads."""

    __tablename__ = "agent_device_events"
    __table_args__ = (
        UniqueConstraint("event_id", name="uq_agent_device_events_event_id"),
        Index("ix_agent_device_events_device_id", "device_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    device_id: Mapped[int] = mapped_column(
        ForeignKey("agent_devices.id", ondelete="CASCADE"), nullable=False
    )
    event_id: Mapped[str] = mapped_column(UUID(as_uuid=False), nullable=False)
    event_type: Mapped[str] = mapped_column(String(32), nullable=False)
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    payload_note: Mapped[str | None] = mapped_column(Text, nullable=True)

    device = relationship("AgentDevice", back_populates="events")
