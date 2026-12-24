"""Request and response shapes for the software domain.

Money is a Decimal and is serialized as a string in JSON. Derived cost fields,
stored_status, effective_status, and renewal_state are computed by the server;
clients never recompute them.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, Field, field_validator

from app.models.software import (
    ALLOCATION_TARGETS,
    BILLING_CYCLES,
    LICENSE_MODELS,
    PRODUCT_STATUSES,
    SUBSCRIPTION_STATUSES,
)

MAX_SEATS = 2_000_000_000


def _upper(value: object) -> object:
    if isinstance(value, str):
        return value.strip().upper()
    return value


def _member(allowed: frozenset[str], label: str):
    def check(value: object) -> object:
        value = _upper(value)
        if value is None:
            return None
        if value not in allowed:
            raise ValueError(f"{label} must be one of: {', '.join(sorted(allowed))}")
        return value

    return check


def _blank_to_none(value: object) -> object:
    if isinstance(value, str):
        cleaned = value.strip()
        return cleaned or None
    return value


# --------------------------------------------------------------------------- products


class ProductBase(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    version: str | None = Field(None, max_length=100)
    vendor_id: int | None = None
    category: str | None = Field(None, max_length=100)
    software_type: str | None = Field(None, max_length=100)
    description: str | None = None
    website: str | None = Field(None, max_length=500)
    product_url: str | None = Field(None, max_length=500)
    owner_employee_id: int | None = None
    department: str | None = Field(None, max_length=100)
    notes: str | None = None

    @field_validator(
        "version",
        "category",
        "software_type",
        "description",
        "website",
        "product_url",
        "department",
        "notes",
        mode="before",
    )
    @classmethod
    def clean_text(cls, value: object) -> object:
        return _blank_to_none(value)

    @field_validator("name", mode="before")
    @classmethod
    def clean_name(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value


class ProductCreate(ProductBase):
    status: str = "ACTIVE"

    @field_validator("status", mode="before")
    @classmethod
    def check_status(cls, value: object) -> object:
        return _member(PRODUCT_STATUSES, "Status")(value)


class ProductUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=255)
    version: str | None = Field(None, max_length=100)
    vendor_id: int | None = None
    category: str | None = Field(None, max_length=100)
    software_type: str | None = Field(None, max_length=100)
    description: str | None = None
    website: str | None = Field(None, max_length=500)
    product_url: str | None = Field(None, max_length=500)
    owner_employee_id: int | None = None
    department: str | None = Field(None, max_length=100)
    notes: str | None = None
    status: str | None = None

    @field_validator(
        "version",
        "category",
        "software_type",
        "description",
        "website",
        "product_url",
        "department",
        "notes",
        mode="before",
    )
    @classmethod
    def clean_text(cls, value: object) -> object:
        return _blank_to_none(value)

    @field_validator("name", mode="before")
    @classmethod
    def clean_name(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value

    @field_validator("status", mode="before")
    @classmethod
    def check_status(cls, value: object) -> object:
        return _member(PRODUCT_STATUSES, "Status")(value)


# ----------------------------------------------------------------------- subscriptions


class SubscriptionBase(BaseModel):
    plan_name: str = Field(..., min_length=1, max_length=255)
    license_model: str
    billing_cycle: str
    custom_cycle_months: int | None = Field(None, ge=1, le=1200)
    currency: str = Field("INR", min_length=3, max_length=3)
    unit_price: Decimal | None = None
    period_cost: Decimal | None = None
    seat_count: int | None = Field(None, le=MAX_SEATS)
    current_period_spend: Decimal | None = None
    budget_amount: Decimal | None = None
    start_date: date
    renewal_date: date | None = None
    trial_end_date: date | None = None
    cancellation_effective_date: date | None = None
    auto_renew: bool = False
    status: str = "ACTIVE"
    contract_reference: str | None = Field(None, max_length=255)
    purchase_order_reference: str | None = Field(None, max_length=255)
    notes: str | None = None
    cost_owner_department: str | None = Field(None, max_length=100)
    onboarded_on: date | None = None

    @field_validator("plan_name", mode="before")
    @classmethod
    def clean_plan(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value

    @field_validator("cost_owner_department", mode="before")
    @classmethod
    def clean_department(cls, value: object) -> object:
        cleaned = _blank_to_none(value)
        return cleaned.strip() if isinstance(cleaned, str) else cleaned

    @field_validator("contract_reference", "purchase_order_reference", "notes", mode="before")
    @classmethod
    def clean_text(cls, value: object) -> object:
        return _blank_to_none(value)

    @field_validator("license_model", mode="before")
    @classmethod
    def check_model(cls, value: object) -> object:
        return _member(LICENSE_MODELS, "License model")(value)

    @field_validator("billing_cycle", mode="before")
    @classmethod
    def check_cycle(cls, value: object) -> object:
        return _member(BILLING_CYCLES, "Billing cycle")(value)

    @field_validator("status", mode="before")
    @classmethod
    def check_status(cls, value: object) -> object:
        return _member(SUBSCRIPTION_STATUSES, "Status")(value)

    @field_validator("currency", mode="before")
    @classmethod
    def check_currency(cls, value: object) -> object:
        return _upper(value)


class SubscriptionCreate(SubscriptionBase):
    pass


class SubscriptionUpdate(BaseModel):
    plan_name: str | None = Field(None, min_length=1, max_length=255)
    license_model: str | None = None
    billing_cycle: str | None = None
    custom_cycle_months: int | None = Field(None, ge=1, le=1200)
    currency: str | None = Field(None, min_length=3, max_length=3)
    unit_price: Decimal | None = None
    period_cost: Decimal | None = None
    seat_count: int | None = Field(None, le=MAX_SEATS)
    current_period_spend: Decimal | None = None
    budget_amount: Decimal | None = None
    start_date: date | None = None
    renewal_date: date | None = None
    trial_end_date: date | None = None
    cancellation_effective_date: date | None = None
    auto_renew: bool | None = None
    status: str | None = None
    contract_reference: str | None = Field(None, max_length=255)
    purchase_order_reference: str | None = Field(None, max_length=255)
    notes: str | None = None
    cost_owner_department: str | None = Field(None, max_length=100)
    onboarded_on: date | None = None

    @field_validator("plan_name", mode="before")
    @classmethod
    def clean_plan(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value

    @field_validator("cost_owner_department", mode="before")
    @classmethod
    def clean_department(cls, value: object) -> object:
        cleaned = _blank_to_none(value)
        return cleaned.strip() if isinstance(cleaned, str) else cleaned

    @field_validator("contract_reference", "purchase_order_reference", "notes", mode="before")
    @classmethod
    def clean_text(cls, value: object) -> object:
        return _blank_to_none(value)

    @field_validator("license_model", mode="before")
    @classmethod
    def check_model(cls, value: object) -> object:
        return _member(LICENSE_MODELS, "License model")(value)

    @field_validator("billing_cycle", mode="before")
    @classmethod
    def check_cycle(cls, value: object) -> object:
        return _member(BILLING_CYCLES, "Billing cycle")(value)

    @field_validator("status", mode="before")
    @classmethod
    def check_status(cls, value: object) -> object:
        return _member(SUBSCRIPTION_STATUSES, "Status")(value)

    @field_validator("currency", mode="before")
    @classmethod
    def check_currency(cls, value: object) -> object:
        return _upper(value)


class RenewRequest(BaseModel):
    """The client sends the new term dates; the server never invents them."""

    new_start_date: date
    new_renewal_date: date
    plan_name: str | None = Field(None, min_length=1, max_length=255)
    billing_cycle: str | None = None
    custom_cycle_months: int | None = Field(None, ge=1, le=1200)
    unit_price: Decimal | None = None
    period_cost: Decimal | None = None
    seat_count: int | None = Field(None, le=MAX_SEATS)
    auto_renew: bool | None = None
    contract_reference: str | None = Field(None, max_length=255)
    purchase_order_reference: str | None = Field(None, max_length=255)

    @field_validator("plan_name", mode="before")
    @classmethod
    def clean_plan(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value

    @field_validator("contract_reference", "purchase_order_reference", mode="before")
    @classmethod
    def clean_text(cls, value: object) -> object:
        return _blank_to_none(value)

    @field_validator("billing_cycle", mode="before")
    @classmethod
    def check_cycle(cls, value: object) -> object:
        return _member(BILLING_CYCLES, "Billing cycle")(value)


class SubscriptionOut(BaseModel):
    id: int
    product_id: int
    plan_name: str
    license_model: str
    billing_cycle: str
    custom_cycle_months: int | None = None
    currency: str
    unit_price: Decimal | None = None
    period_cost: Decimal | None = None
    seat_count: int | None = None
    current_period_spend: Decimal | None = None
    budget_amount: Decimal | None = None
    start_date: date
    renewal_date: date | None = None
    trial_end_date: date | None = None
    cancellation_effective_date: date | None = None
    auto_renew: bool = False
    status: str
    contract_reference: str | None = None
    purchase_order_reference: str | None = None
    notes: str | None = None
    cost_owner_department: str | None = None
    onboarded_on: date | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None

    # Computed on read. No job writes these.
    stored_status: str = ""
    effective_status: str = ""
    renewal_state: str = ""
    days_until_renewal: int | None = None
    health_level: str | None = None
    health_reasons: list[str] = []

    # Derived cost fields. Null is unknown, not zero.
    months_in_cycle: int | None = None
    monthly_recurring: Decimal | None = None
    annualized_recurring: Decimal | None = None
    cost_per_seat_per_period: Decimal | None = None
    one_time_expenditure: Decimal | None = None
    committed_period_cost: Decimal | None = None
    actual_usage_spend: Decimal | None = None
    # Budget is an estimate, never actual spend.
    estimated_usage_spend: Decimal | None = None
    spend_basis: str = "NONE"
    open_allocated_quantity: int = 0
    unused_seats: int | None = None
    unused_monthly_cost: Decimal | None = None

    model_config = {"from_attributes": True}


# ------------------------------------------------------------------------ allocations


class AllocationTarget(BaseModel):
    target_type: str
    employee_id: int | None = None
    department: str | None = Field(None, max_length=100)
    label: str | None = Field(None, max_length=255)
    quantity: int | None = Field(None, ge=1, le=MAX_SEATS)
    notes: str | None = None

    @field_validator("target_type", mode="before")
    @classmethod
    def check_target(cls, value: object) -> object:
        return _member(ALLOCATION_TARGETS, "Target type")(value)

    @field_validator("department", "label", "notes", mode="before")
    @classmethod
    def clean_text(cls, value: object) -> object:
        return _blank_to_none(value)


class AllocationCreate(AllocationTarget):
    """Assign. Quantity defaults to 1."""


class AllocationReassign(AllocationTarget):
    allocation_id: int


class AllocationRevoke(BaseModel):
    allocation_id: int
    notes: str | None = None

    @field_validator("notes", mode="before")
    @classmethod
    def clean_text(cls, value: object) -> object:
        return _blank_to_none(value)


class AllocationOut(BaseModel):
    id: int
    subscription_id: int
    product_id: int | None = None
    product_name: str | None = None
    plan_name: str | None = None
    target_type: str
    employee_id: int | None = None
    employee_name: str | None = None
    department: str | None = None
    label: str | None = None
    quantity: int
    allocated_at: datetime
    revoked_at: datetime | None = None
    notes: str | None = None
    is_open: bool = True

    model_config = {"from_attributes": True}


# ------------------------------------------------------------------ history and terms


class RenewalTermOut(BaseModel):
    id: int
    subscription_id: int
    renewed_at: datetime
    actor_email: str | None = None
    performed_by: str | None = None
    previous_plan_name: str
    new_plan_name: str
    previous_start_date: date
    new_start_date: date
    previous_renewal_date: date | None = None
    new_renewal_date: date | None = None
    previous_billing_cycle: str
    new_billing_cycle: str
    previous_custom_cycle_months: int | None = None
    new_custom_cycle_months: int | None = None
    license_model: str
    currency: str
    previous_unit_price: Decimal | None = None
    new_unit_price: Decimal | None = None
    previous_period_cost: Decimal | None = None
    new_period_cost: Decimal | None = None
    previous_seat_count: int | None = None
    new_seat_count: int | None = None
    auto_renew: bool = False
    contract_reference: str | None = None
    purchase_order_reference: str | None = None

    model_config = {"from_attributes": True}


class CostChangeOut(BaseModel):
    id: int
    subscription_id: int
    source: str
    renewal_term_id: int | None = None
    previous_unit_price: Decimal | None = None
    new_unit_price: Decimal | None = None
    previous_period_cost: Decimal | None = None
    new_period_cost: Decimal | None = None
    previous_seat_count: int | None = None
    new_seat_count: int | None = None
    previous_currency: str | None = None
    new_currency: str | None = None
    previous_billing_cycle: str | None = None
    new_billing_cycle: str | None = None
    previous_custom_cycle_months: int | None = None
    new_custom_cycle_months: int | None = None
    actor_email: str | None = None
    created_at: datetime | None = None

    model_config = {"from_attributes": True}


class HistoryOut(BaseModel):
    id: int
    product_id: int
    subscription_id: int | None = None
    action: str
    description: str
    performed_by: str | None = None
    actor_email: str | None = None
    event_date: date | None = None
    metadata: dict[str, Any] | None = Field(None, validation_alias="metadata_json")
    created_at: datetime | None = None

    model_config = {"from_attributes": True, "populate_by_name": True}


class AttachmentOut(BaseModel):
    id: int
    product_id: int
    kind: str
    original_filename: str
    content_type: str
    size_bytes: int
    uploaded_by: str | None = None
    created_at: datetime

    model_config = {"from_attributes": True}


# ----------------------------------------------------------------------------- views


class SubscriptionDetail(SubscriptionOut):
    product_name: str | None = None
    allocations: list[AllocationOut] = []
    renewal_terms: list[RenewalTermOut] = []
    cost_changes: list[CostChangeOut] = []


class ProductOut(BaseModel):
    id: int
    name: str
    version: str | None = None
    vendor_id: int | None = None
    vendor_name: str | None = None
    category: str | None = None
    software_type: str | None = None
    description: str | None = None
    website: str | None = None
    product_url: str | None = None
    status: str
    owner_employee_id: int | None = None
    owner_name: str | None = None
    department: str | None = None
    notes: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None

    model_config = {"from_attributes": True}


class ProductListOut(ProductOut):
    subscription_count: int = 0
    open_allocated_quantity: int = 0
    purchased_seats: int | None = None
    utilization_percent: Decimal | None = None
    next_renewal_date: date | None = None
    worst_renewal_state: str | None = None
    monthly_recurring_by_currency: dict[str, Decimal] = {}
    subscriptions: list[SubscriptionOut] = []


class ProductDetail(ProductOut):
    subscriptions: list[SubscriptionDetail] = []
    history: list[HistoryOut] = []
    attachments: list[AttachmentOut] = []
    health_level: str | None = None
    health_reasons: list[str] = []


class CurrencyTotals(BaseModel):
    currency: str
    monthly_recurring: Decimal
    annualized_recurring: Decimal
    one_time: Decimal
    # Actual usage spend and budget are separate; they are never added together.
    actual_usage: Decimal
    budget: Decimal
    spend_basis: str = "NONE"
    unused_monthly: Decimal
    omitted_unknown_price_count: int
    subscription_count: int


class SoftwareSummary(BaseModel):
    product_count: int
    active_product_count: int
    subscription_count: int
    open_allocation_count: int
    by_effective_status: dict[str, int]
    by_renewal_state: dict[str, int]
    renewals_due_30_days: int
    awaiting_confirmation_count: int
    overdue_count: int
    critical_count: int
    warning_count: int
    by_currency: list[CurrencyTotals]


class RenewalRow(BaseModel):
    subscription_id: int
    product_id: int
    product_name: str
    vendor_name: str | None = None
    plan_name: str
    currency: str
    period_cost: Decimal | None = None
    renewal_date: date | None = None
    days_until_renewal: int | None = None
    auto_renew: bool = False
    stored_status: str
    effective_status: str
    renewal_state: str


class BreakdownRow(BaseModel):
    key: str
    label: str
    subscription_count: int
    monthly_recurring: Decimal
    annualized_recurring: Decimal
    one_time: Decimal
    actual_usage: Decimal
    budget: Decimal


class RenewalExposure(BaseModel):
    window_days: int
    subscription_count: int
    committed_period_cost: Decimal


class CurrencyAnalytics(BaseModel):
    currency: str
    by_vendor: list[BreakdownRow]
    by_category: list[BreakdownRow]
    renewal_exposure: list[RenewalExposure]


class SeriesPoint(BaseModel):
    month: str
    # Monthly recurring per currency, reconstructed from cost-change rows.
    monthly_recurring: dict[str, Decimal]


class SoftwareAnalytics(BaseModel):
    by_currency: list[CurrencyAnalytics]
    monthly_series: list[SeriesPoint]
