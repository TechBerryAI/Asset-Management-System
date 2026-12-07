from datetime import date
from decimal import Decimal

from pydantic import BaseModel


class CurrencyAmount(BaseModel):
    currency: str
    # Contracted: fixed recurring plans, converted to a monthly figure.
    monthly: Decimal
    annual: Decimal
    possible_saving_monthly: Decimal
    # Fixed plans whose price is not recorded, so they are not in the totals.
    unpriced_plans: int = 0
    # Usage and API plans: what was recorded as billed this month.
    usage_this_month: Decimal = Decimal("0")
    # Monthly budget of usage plans that have nothing recorded for this month yet (never added to usage).
    usage_budget_not_reported: Decimal = Decimal("0")
    # One-time and perpetual purchases, listed apart from the monthly figure.
    one_time_this_month: Decimal = Decimal("0")
    one_time_this_year: Decimal = Decimal("0")
    # A reference sum only, never called "actual": contracted monthly + usage recorded this month +
    # one-time charges dated this month. The three parts are always returned beside it.
    combined_this_month: Decimal = Decimal("0")


class AiSpendSummary(BaseModel):
    as_of: date
    totals: list[CurrencyAmount]
    active_tools: int
    tools_added_this_month: int
    active_plans: int
    seats_bought: int
    seats_used: int
    unused_seats: int
    renewals_due_30_days: int
    # Usage and API plans in use, and plans (trial, pending, suspended) left out of the totals for now.
    usage_plans: int = 0
    not_counted_plans: int = 0


class AiToolRow(BaseModel):
    product_id: int
    product_name: str
    vendor_name: str | None = None
    departments: list[str]
    currency: str
    plan_count: int
    seats_bought: int | None = None
    seats_used: int
    unused_seats: int | None = None
    monthly_cost: Decimal
    annual_cost: Decimal
    usage_this_month: Decimal = Decimal("0")
    possible_saving_monthly: Decimal
    next_renewal_date: date | None = None
    onboarded_on: date | None = None
    unpriced_plans: int = 0


class AiDepartmentRow(BaseModel):
    department: str
    currency: str
    tool_count: int
    seats_bought: int
    seats_used: int
    monthly_cost: Decimal
    annual_cost: Decimal
    usage_this_month: Decimal = Decimal("0")


class AiTrendPoint(BaseModel):
    month: str
    # Contracted monthly cost of the plans that were running at the end of the month.
    monthly_by_currency: dict[str, Decimal]
    # Usage recorded for the month, and one-time purchases dated in it.
    usage_by_currency: dict[str, Decimal] = {}
    one_time_by_currency: dict[str, Decimal] = {}


class AiRenewalRow(BaseModel):
    subscription_id: int
    product_id: int
    product_name: str
    plan_name: str
    vendor_name: str | None = None
    currency: str
    period_cost: Decimal | None = None
    renewal_date: date | None = None
    days_until_renewal: int | None = None
    auto_renew: bool
    renewal_state: str


class AiUsageRow(BaseModel):
    """A usage-based (API, pay as you go) plan and what was recorded for it."""

    subscription_id: int
    product_id: int
    product_name: str
    plan_name: str
    department: str
    currency: str
    status: str
    this_month: Decimal | None = None
    last_month: Decimal | None = None
    budget_monthly: Decimal | None = None
    # ACTUAL when this month has an entry, BUDGET when only a budget is known, otherwise NONE.
    basis: str
    over_budget: bool = False
    last_recorded_month: str | None = None


class AiOneTimeRow(BaseModel):
    subscription_id: int
    product_id: int
    product_name: str
    plan_name: str
    vendor_name: str | None = None
    department: str
    currency: str
    amount: Decimal | None = None
    charged_on: date
    status: str


class AiNotCountedRow(BaseModel):
    subscription_id: int
    product_id: int
    product_name: str
    plan_name: str
    department: str
    status: str
    currency: str
    monthly_cost: Decimal | None = None
    trial_end_date: date | None = None
    renewal_date: date | None = None
    reason: str


class AiAlert(BaseModel):
    # RENEWAL, NEW_TOOL, UNUSED_SEATS, BUDGET_EXCEEDED, USAGE_MISSING
    kind: str
    # critical, warning or info
    severity: str
    product_id: int
    product_name: str
    subscription_id: int | None = None
    plan_name: str | None = None
    message: str
    currency: str | None = None
    amount: Decimal | None = None
