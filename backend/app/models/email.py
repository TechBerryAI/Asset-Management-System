"""Vendor emails (plan item 3): admin-edited templates and the outbox every email goes through."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base

OUTBOX_STATUSES = ("QUEUED", "SENT", "FAILED", "CANCELLED")
OUTBOX_KINDS = ("ORIGINAL", "REMINDER", "ESCALATION", "ALERT", "TEST")


class EmailTemplate(Base):
    """An admin's version of a built-in template. Without a row, the built-in text is used."""

    __tablename__ = "email_templates"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(40), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    subject: Mapped[str] = mapped_column(String(300), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    updated_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class EmailOutbox(Base):
    """Every email the system sends: queued, sent, failed after retries, or cancelled."""

    __tablename__ = "email_outbox"
    __table_args__ = (
        Index("ix_email_outbox_related", "related_type", "related_id"),
        Index("ix_email_outbox_due", "status", "next_attempt_at"),
        Index("ix_email_outbox_reminder", "next_reminder_at"),
        CheckConstraint("status IN ('QUEUED', 'SENT', 'FAILED', 'CANCELLED')", name="ck_email_outbox_status"),
        CheckConstraint(
            "kind IN ('ORIGINAL', 'REMINDER', 'ESCALATION', 'ALERT', 'TEST')", name="ck_email_outbox_kind"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    reference_no: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    template_code: Mapped[str | None] = mapped_column(String(40), nullable=True)
    kind: Mapped[str] = mapped_column(String(20), nullable=False, default="ORIGINAL", server_default="ORIGINAL")
    to_addrs: Mapped[str] = mapped_column(Text, nullable=False)
    cc_addrs: Mapped[str | None] = mapped_column(Text, nullable=True)
    subject: Mapped[str] = mapped_column(String(300), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    attachment_file_ids: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    # repair, purchase, approval, ticket ... and that record's id.
    related_type: Mapped[str | None] = mapped_column(String(30), nullable=True)
    related_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    asset_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    vendor_id: Mapped[int | None] = mapped_column(ForeignKey("vendors.id"), nullable=True, index=True)
    # A reminder or escalation points at the first email of its thread.
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("email_outbox.id"), nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="QUEUED", server_default="QUEUED")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Reminders: sent when the vendor has not replied by next_reminder_at.
    expects_reply: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    reminder_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    next_reminder_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    replied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    replied_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    escalated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_by_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Who sent it. A failed send is reported to this person only. Never taken from a request body.
    created_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    # Set when the failure alert for this email was handled, so it is never raised twice.
    failure_alerted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
