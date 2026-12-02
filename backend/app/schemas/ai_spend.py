from datetime import date
from decimal import Decimal

from pydantic import BaseModel


class CurrencyAmount(BaseModel):
    currency: str
    monthly: Decimal
    annual: Decimal
    possible_saving_monthly: Decimal
    # Plans whose price is not recorded, so they are not in the totals.
    unpriced_plans: int = 0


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


class AiTrendPoint(BaseModel):
    month: str
    monthly_by_currency: dict[str, Decimal]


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
