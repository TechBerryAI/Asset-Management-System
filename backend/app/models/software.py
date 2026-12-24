"""Software products, subscriptions, allocations, and commercial history."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.sql import func

from app.core.database import Base

SEAT_QUANTITY_MODELS = frozenset(
    {"PER_USER", "PER_SEAT", "CONCURRENT", "DEVICE", "VOLUME"}
)
LICENSE_MODELS = frozenset(
    {
        "PER_USER",
        "PER_SEAT",
        "ORGANIZATION",
        "CONCURRENT",
        "DEVICE",
        "VOLUME",
        "USAGE",
        "CONSUMPTION",
        "PERPETUAL",
    }
)
BILLING_CYCLES = frozenset(
    {"MONTHLY", "QUARTERLY", "HALF_YEARLY", "ANNUAL", "ONE_TIME", "USAGE", "CUSTOM"}
)
PRODUCT_STATUSES = frozenset({"ACTIVE", "INACTIVE", "ARCHIVED"})
SUBSCRIPTION_STATUSES = frozenset(
    {
        "ACTIVE",
        "TRIAL",
        "PENDING",
        "SUSPENDED",
        "EXPIRED",
        "CANCELLED",
        "RENEWING",
        "ARCHIVED",
    }
)
ALLOCATION_TARGETS = frozenset(
    {"EMPLOYEE", "DEPARTMENT", "ORGANIZATION", "SERVICE_ACCOUNT"}
)
COST_CHANGE_SOURCES = frozenset({"EDIT", "RENEWAL"})
ATTACHMENT_KINDS = frozenset(
    {"INVOICE", "CONTRACT", "PURCHASE_ORDER", "LICENSE_AGREEMENT"}
)


class SoftwareProduct(Base):
    __tablename__ = "software_products"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    version: Mapped[str | None] = mapped_column(String(100), nullable=True)
    vendor_id: Mapped[int | None] = mapped_column(
        ForeignKey("vendors.id"), nullable=True, index=True
    )
    category: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)
    software_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    website: Mapped[str | None] = mapped_column(String(500), nullable=True)
    product_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    status: Mapped[str] = mapped_column(
        String(50), nullable=False, default="ACTIVE", server_default="ACTIVE", index=True
    )
    owner_employee_id: Mapped[int | None] = mapped_column(
        ForeignKey("employees.id"), nullable=True, index=True
    )
    department: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    vendor = relationship("Vendor")
    owner = relationship("Employee", foreign_keys=[owner_employee_id])
    subscriptions = relationship(
        "SoftwareSubscription", back_populates="product", cascade="all, delete-orphan"
    )
    history = relationship(
        "SoftwareHistory", back_populates="product", cascade="all, delete-orphan"
    )
    attachments = relationship(
        "SoftwareAttachment",
        back_populates="product",
        cascade="all, delete-orphan",
        order_by="SoftwareAttachment.created_at.desc()",
    )


class SoftwareSubscription(Base):
    __tablename__ = "software_subscriptions"
    __table_args__ = (
        Index("ix_software_subscriptions_product_status", "product_id", "status"),
        Index("ix_software_subscriptions_renewal_date", "renewal_date"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    product_id: Mapped[int] = mapped_column(
        ForeignKey("software_products.id"), nullable=False, index=True
    )
    plan_name: Mapped[str] = mapped_column(String(255), nullable=False)
    license_model: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    billing_cycle: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    custom_cycle_months: Mapped[int | None] = mapped_column(Integer, nullable=True)
    currency: Mapped[str] = mapped_column(
        String(3), nullable=False, default="INR", server_default="INR"
    )
    unit_price: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    period_cost: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    seat_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    current_period_spend: Mapped[Decimal | None] = mapped_column(
        Numeric(12, 2), nullable=True
    )
    budget_amount: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    renewal_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    trial_end_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    cancellation_effective_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    auto_renew: Mapped[bool] = mapped_column(
        nullable=False, default=False, server_default=text("false")
    )
    status: Mapped[str] = mapped_column(
        String(50), nullable=False, default="ACTIVE", server_default="ACTIVE", index=True
    )
    contract_reference: Mapped[str | None] = mapped_column(String(255), nullable=True)
    purchase_order_reference: Mapped[str | None] = mapped_column(String(255), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Department whose budget pays for this plan (AI spend by department). Falls back to
    # the product's department when empty.
    cost_owner_department: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)
    # When the tool was taken into use, for "tools added this month".
    onboarded_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    product = relationship("SoftwareProduct", back_populates="subscriptions")
    allocations = relationship(
        "SoftwareAllocation", back_populates="subscription", cascade="all, delete-orphan"
    )
    cost_changes = relationship(
        "SoftwareCostChange", back_populates="subscription", cascade="all, delete-orphan"
    )
    renewal_terms = relationship(
        "SoftwareRenewalTerm", back_populates="subscription", cascade="all, delete-orphan"
    )
    usage_entries = relationship(
        "SoftwareUsageEntry",
        back_populates="subscription",
        cascade="all, delete-orphan",
        order_by="SoftwareUsageEntry.period.desc()",
    )


class SoftwareAllocation(Base):
    __tablename__ = "software_allocations"
    __table_args__ = (
        Index(
            "uq_software_allocations_one_open_employee",
            "subscription_id",
            "employee_id",
            unique=True,
            postgresql_where=text(
                "revoked_at IS NULL AND target_type = 'EMPLOYEE' AND employee_id IS NOT NULL"
            ),
        ),
        Index("ix_software_allocations_employee_open", "employee_id", "revoked_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    subscription_id: Mapped[int] = mapped_column(
        ForeignKey("software_subscriptions.id"), nullable=False, index=True
    )
    target_type: Mapped[str] = mapped_column(String(50), nullable=False)
    employee_id: Mapped[int | None] = mapped_column(
        ForeignKey("employees.id"), nullable=True, index=True
    )
    department: Mapped[str | None] = mapped_column(String(100), nullable=True)
    label: Mapped[str | None] = mapped_column(String(255), nullable=True)
    quantity: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default="1"
    )
    allocated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    subscription = relationship("SoftwareSubscription", back_populates="allocations")
    employee = relationship("Employee")


class SoftwareRenewalTerm(Base):
    __tablename__ = "software_renewal_terms"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    subscription_id: Mapped[int] = mapped_column(
        ForeignKey("software_subscriptions.id"), nullable=False, index=True
    )
    renewed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    actor_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    performed_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    previous_plan_name: Mapped[str] = mapped_column(String(255), nullable=False)
    new_plan_name: Mapped[str] = mapped_column(String(255), nullable=False)
    previous_start_date: Mapped[date] = mapped_column(Date, nullable=False)
    new_start_date: Mapped[date] = mapped_column(Date, nullable=False)
    previous_renewal_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    new_renewal_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    previous_billing_cycle: Mapped[str] = mapped_column(String(50), nullable=False)
    new_billing_cycle: Mapped[str] = mapped_column(String(50), nullable=False)
    previous_custom_cycle_months: Mapped[int | None] = mapped_column(Integer, nullable=True)
    new_custom_cycle_months: Mapped[int | None] = mapped_column(Integer, nullable=True)
    license_model: Mapped[str] = mapped_column(String(50), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    previous_unit_price: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    new_unit_price: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    previous_period_cost: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    new_period_cost: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    previous_seat_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    new_seat_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    auto_renew: Mapped[bool] = mapped_column(nullable=False, default=False)
    contract_reference: Mapped[str | None] = mapped_column(String(255), nullable=True)
    purchase_order_reference: Mapped[str | None] = mapped_column(String(255), nullable=True)

    subscription = relationship("SoftwareSubscription", back_populates="renewal_terms")
    cost_change = relationship(
        "SoftwareCostChange",
        back_populates="renewal_term",
        uselist=False,
    )


class SoftwareCostChange(Base):
    __tablename__ = "software_cost_changes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    subscription_id: Mapped[int] = mapped_column(
        ForeignKey("software_subscriptions.id"), nullable=False, index=True
    )
    source: Mapped[str] = mapped_column(String(20), nullable=False)
    renewal_term_id: Mapped[int | None] = mapped_column(
        ForeignKey("software_renewal_terms.id"), nullable=True, index=True
    )
    previous_unit_price: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    new_unit_price: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    previous_period_cost: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    new_period_cost: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    previous_seat_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    new_seat_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    previous_currency: Mapped[str | None] = mapped_column(String(3), nullable=True)
    new_currency: Mapped[str | None] = mapped_column(String(3), nullable=True)
    previous_billing_cycle: Mapped[str | None] = mapped_column(String(50), nullable=True)
    new_billing_cycle: Mapped[str | None] = mapped_column(String(50), nullable=True)
    previous_custom_cycle_months: Mapped[int | None] = mapped_column(Integer, nullable=True)
    new_custom_cycle_months: Mapped[int | None] = mapped_column(Integer, nullable=True)
    actor_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )

    subscription = relationship("SoftwareSubscription", back_populates="cost_changes")
    renewal_term = relationship("SoftwareRenewalTerm", back_populates="cost_change")


class SoftwareUsageEntry(Base):
    """What a usage-based plan (API, pay as you go) was billed in one month."""

    __tablename__ = "software_usage_entries"
    __table_args__ = (
        UniqueConstraint("subscription_id", "period", name="uq_software_usage_entries_subscription_period"),
        CheckConstraint("amount >= 0", name="ck_software_usage_entries_amount"),
        CheckConstraint("EXTRACT(DAY FROM period) = 1", name="ck_software_usage_entries_first_of_month"),
        Index("ix_software_usage_entries_period", "period"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    subscription_id: Mapped[int] = mapped_column(
        ForeignKey("software_subscriptions.id", ondelete="CASCADE"), nullable=False
    )
    # First day of the month the amount belongs to.
    period: Mapped[date] = mapped_column(Date, nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    recorded_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    actor_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    subscription = relationship("SoftwareSubscription", back_populates="usage_entries")


class SoftwareHistory(Base):
    __tablename__ = "software_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    product_id: Mapped[int] = mapped_column(
        ForeignKey("software_products.id"), nullable=False, index=True
    )
    subscription_id: Mapped[int | None] = mapped_column(
        ForeignKey("software_subscriptions.id"), nullable=True, index=True
    )
    action: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    performed_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    actor_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    event_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    metadata_json: Mapped[dict | None] = mapped_column("metadata", JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )

    product = relationship("SoftwareProduct", back_populates="history")
    subscription = relationship("SoftwareSubscription")


class SoftwareAttachment(Base):
    __tablename__ = "software_attachments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    product_id: Mapped[int] = mapped_column(
        ForeignKey("software_products.id"), nullable=False, index=True
    )
    kind: Mapped[str] = mapped_column(String(50), nullable=False)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    stored_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(String(100), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    file_data: Mapped[bytes] = mapped_column(LargeBinary, nullable=False, deferred=True)
    uploaded_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    product = relationship("SoftwareProduct", back_populates="attachments")
