"""Asset tickets raised from outside systems (TasQBerry first) and the integration event log.

asset_tickets: one row per asset issue. external_system + external_ticket_id is unique,
so a webhook delivered twice can never create a second ticket.
integration_events: every message in or out, with its outcome and retries. Inbound
events are unique per system + event id (duplicate deliveries are recorded once).
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base

TICKET_STATUSES = ("NEW", "UNDER_DIAGNOSIS", "SENT_TO_VENDOR", "IN_REPAIR", "WAITING_APPROVAL", "RESOLVED", "CLOSED")
TICKET_PRIORITIES = ("LOW", "NORMAL", "HIGH", "CRITICAL")
EVENT_STATUSES = ("RECEIVED", "PROCESSED", "DUPLICATE", "REJECTED", "FAILED", "QUEUED", "HELD", "SENT")


class AssetTicket(Base):
    __tablename__ = "asset_tickets"
    __table_args__ = (
        UniqueConstraint("external_system", "external_ticket_id", name="uq_asset_tickets_external"),
        CheckConstraint(
            "status IN ('NEW', 'UNDER_DIAGNOSIS', 'SENT_TO_VENDOR', 'IN_REPAIR', 'WAITING_APPROVAL', 'RESOLVED', 'CLOSED')",
            name="ck_asset_tickets_status",
        ),
        CheckConstraint("priority IN ('LOW', 'NORMAL', 'HIGH', 'CRITICAL')", name="ck_asset_tickets_priority"),
        Index("ix_asset_tickets_status_match", "status", "needs_asset_match"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    organization_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    ticket_no: Mapped[str | None] = mapped_column(String(40), nullable=True, unique=True)
    # MANUAL for tickets raised in this system; TASQBERRY for tickets that came from it.
    source: Mapped[str] = mapped_column(String(20), nullable=False, default="MANUAL", server_default="MANUAL")
    external_system: Mapped[str | None] = mapped_column(String(30), nullable=True)
    external_ticket_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    external_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    external_status: Mapped[str | None] = mapped_column(String(30), nullable=True)
    asset_id: Mapped[int | None] = mapped_column(ForeignKey("assets.id"), nullable=True, index=True)
    employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"), nullable=True, index=True)
    # What the reporter sent, kept as received so a manual match can be checked against it.
    reporter_code: Mapped[str | None] = mapped_column(String(50), nullable=True)
    reporter_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    asset_code_hint: Mapped[str | None] = mapped_column(String(50), nullable=True)
    serial_hint: Mapped[str | None] = mapped_column(String(100), nullable=True)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    priority: Mapped[str] = mapped_column(String(20), nullable=False, default="NORMAL", server_default="NORMAL")
    external_priority: Mapped[str | None] = mapped_column(String(10), nullable=True)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="NEW", server_default="NEW", index=True)
    needs_asset_match: Mapped[bool] = mapped_column(nullable=False, default=False, server_default="false")
    match_method: Mapped[str | None] = mapped_column(String(30), nullable=True)
    assigned_to_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    repair_id: Mapped[int | None] = mapped_column(ForeignKey("asset_repairs.id"), nullable=True)
    approval_request_id: Mapped[int | None] = mapped_column(ForeignKey("approval_requests.id"), nullable=True)
    resolution: Mapped[str | None] = mapped_column(Text, nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    asset = relationship("Asset")
    employee = relationship("Employee")
    comments = relationship("AssetTicketComment", back_populates="ticket", order_by="AssetTicketComment.id")


class AssetTicketComment(Base):
    """Activity on a ticket: comments from TasQBerry and notes made here."""

    __tablename__ = "asset_ticket_comments"
    __table_args__ = (
        UniqueConstraint("ticket_id", "external_comment_id", name="uq_asset_ticket_comments_external"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey("asset_tickets.id"), nullable=False, index=True)
    source: Mapped[str] = mapped_column(String(20), nullable=False)
    external_comment_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    author_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    ticket = relationship("AssetTicket", back_populates="comments")


class IntegrationEvent(Base):
    __tablename__ = "integration_events"
    __table_args__ = (
        Index("ix_integration_events_due", "status", "next_attempt_at"),
        Index("ix_integration_events_system_ticket", "system", "external_ticket_id"),
        Index(
            "uq_integration_events_inbound",
            "system",
            "event_id",
            unique=True,
            postgresql_where=text("direction = 'IN' AND event_id IS NOT NULL"),
        ),
        CheckConstraint("direction IN ('IN', 'OUT')", name="ck_integration_events_direction"),
        CheckConstraint(
            "status IN ('RECEIVED', 'PROCESSED', 'DUPLICATE', 'REJECTED', 'FAILED', 'QUEUED', 'HELD', 'SENT')",
            name="ck_integration_events_status",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    organization_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    system: Mapped[str] = mapped_column(String(30), nullable=False)
    direction: Mapped[str] = mapped_column(String(3), nullable=False)
    event_type: Mapped[str] = mapped_column(String(60), nullable=False)
    # The sender's id for an inbound event; unique with system for inbound events only.
    event_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    external_ticket_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    ticket_id: Mapped[int | None] = mapped_column(ForeignKey("asset_tickets.id"), nullable=True, index=True)
    # Only the fields this system uses are kept; nothing else the sender included.
    payload: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
