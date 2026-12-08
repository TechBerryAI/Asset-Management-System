"""Approval workflow (plan item 9): rules, requests and their steps."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base

# Types the database accepts. REPLACEMENT is kept for old rows only: a replacement needs no approval.
REQUEST_TYPES = ("PROCUREMENT", "REPLACEMENT", "DISPOSAL", "OTHER")
# Types that go through approval. To replace an item, IT does it directly; buying the new item is a Procurement request.
APPROVAL_TYPES = ("PROCUREMENT", "DISPOSAL", "OTHER")
REQUEST_STATUSES = ("DRAFT", "PENDING", "SENT_BACK", "APPROVED", "REJECTED", "CANCELLED", "COMPLETED")
STEP_STATUSES = ("WAITING", "PENDING", "APPROVED", "REJECTED", "SENT_BACK", "CANCELLED")


class ApprovalRule(Base):
    """One chain of approvers for a request type and an amount range."""

    __tablename__ = "approval_rules"
    __table_args__ = (
        CheckConstraint(
            "request_type IN ('PROCUREMENT', 'REPLACEMENT', 'DISPOSAL', 'OTHER')", name="ck_approval_rules_type"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # Empty today (one company). Ready for organisation-level separation in a SaaS release.
    organization_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    request_type: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    # Only for requests raised by this department. Empty: every department.
    department: Mapped[str | None] = mapped_column(String(30), nullable=True)
    min_amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    max_amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    # [{"label": "Operations approval", "approver_user_ids": [..], "time_limit_days": 2}]
    steps: Mapped[list] = mapped_column(JSONB, nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    updated_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class ApprovalRequest(Base):
    __tablename__ = "approval_requests"
    __table_args__ = (
        CheckConstraint(
            "request_type IN ('PROCUREMENT', 'REPLACEMENT', 'DISPOSAL', 'OTHER')", name="ck_approval_requests_type"
        ),
        CheckConstraint(
            "status IN ('DRAFT', 'PENDING', 'SENT_BACK', 'APPROVED', 'REJECTED', 'CANCELLED', 'COMPLETED')",
            name="ck_approval_requests_status",
        ),
        Index("ix_approval_requests_asset_status", "asset_id", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    organization_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    reference_no: Mapped[str | None] = mapped_column(String(40), nullable=True, unique=True)
    request_type: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="DRAFT", server_default="DRAFT", index=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    # The requester's department when the request was raised.
    department: Mapped[str | None] = mapped_column(String(30), nullable=True)
    details: Mapped[str | None] = mapped_column(Text, nullable=True)
    asset_id: Mapped[int | None] = mapped_column(ForeignKey("assets.id"), nullable=True)
    item_description: Mapped[str | None] = mapped_column(String(300), nullable=True)
    specifications: Mapped[str | None] = mapped_column(Text, nullable=True)
    quantity: Mapped[int | None] = mapped_column(Integer, nullable=True)
    estimated_cost: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="INR", server_default="INR")
    # Vendors to ask for quotations once a procurement is approved.
    vendor_ids: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    rule_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    rule_snapshot: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    current_step: Mapped[int | None] = mapped_column(Integer, nullable=True)
    round: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    # The account that raised it. Name and email are copied so the record survives
    # the account being deleted (the id is then cleared).
    requested_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    requested_by_name: Mapped[str] = mapped_column(String(255), nullable=False)
    requested_by_email: Mapped[str] = mapped_column(String(255), nullable=False)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completion_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Quotations: asked of vendors, recorded, and one chosen for approval.
    quotation_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    selected_quotation_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # The order placed with the chosen vendor once the request is approved.
    order_placed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    order_reference: Mapped[str | None] = mapped_column(String(60), nullable=True)
    order_vendor_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    order_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    ordered_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    asset = relationship("Asset")
    steps = relationship(
        "ApprovalStep",
        back_populates="request",
        order_by="[ApprovalStep.round, ApprovalStep.step_no]",
        cascade="all, delete-orphan",
    )
    quotations = relationship(
        "ApprovalQuotation",
        back_populates="request",
        order_by="ApprovalQuotation.id",
        cascade="all, delete-orphan",
    )


class ApprovalStep(Base):
    __tablename__ = "approval_steps"
    __table_args__ = (
        CheckConstraint(
            "status IN ('WAITING', 'PENDING', 'APPROVED', 'REJECTED', 'SENT_BACK', 'CANCELLED')",
            name="ck_approval_steps_status",
        ),
        Index("ix_approval_steps_due", "status", "due_at"),
        # One step number per round: a double click cannot create a second step 2.
        UniqueConstraint("request_id", "round", "step_no", name="uq_approval_steps_round_step"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    request_id: Mapped[int] = mapped_column(ForeignKey("approval_requests.id"), nullable=False, index=True)
    # A request sent back and submitted again gets a new round of steps; old rounds stay as history.
    round: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    step_no: Mapped[int] = mapped_column(Integer, nullable=False)
    label: Mapped[str] = mapped_column(String(120), nullable=False)
    # With no named approvers, people of this department act on the step (Admins always can).
    approver_department: Mapped[str | None] = mapped_column(String(30), nullable=True)
    # Or the people holding this designation, such as "CEO".
    approver_designation: Mapped[str | None] = mapped_column(String(60), nullable=True)
    approver_user_ids: Mapped[list] = mapped_column(JSONB, nullable=False, default=list, server_default="[]")
    backup_user_ids: Mapped[list] = mapped_column(JSONB, nullable=False, default=list, server_default="[]")
    time_limit_days: Mapped[int] = mapped_column(Integer, nullable=False, default=2, server_default="2")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="WAITING", server_default="WAITING")
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reminded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    escalated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    acted_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    acted_by_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    acted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    request = relationship("ApprovalRequest", back_populates="steps")


class ApprovalQuotation(Base):
    """A vendor's quotation for a request. The one marked selected goes to the approvers."""

    __tablename__ = "approval_quotations"
    __table_args__ = (CheckConstraint("amount >= 0", name="ck_approval_quotations_amount"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    request_id: Mapped[int] = mapped_column(ForeignKey("approval_requests.id", ondelete="CASCADE"), nullable=False, index=True)
    vendor_id: Mapped[int | None] = mapped_column(ForeignKey("vendors.id", ondelete="SET NULL"), nullable=True)
    # Copied so the quotation still reads right if the vendor is renamed or removed.
    vendor_name: Mapped[str] = mapped_column(String(255), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="INR", server_default="INR")
    valid_until: Mapped[date | None] = mapped_column(Date, nullable=True)
    delivery_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    recorded_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    request = relationship("ApprovalRequest", back_populates="quotations")
