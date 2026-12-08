"""Canonical software subscription cost formulas and write-time money rules."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from fastapi import HTTPException

from app.models.software import SEAT_QUANTITY_MODELS

MONEY = Decimal("0.01")
ZERO = Decimal("0")

CYCLE_MONTHS = {
    "MONTHLY": 1,
    "QUARTERLY": 3,
    "HALF_YEARLY": 6,
    "ANNUAL": 12,
}


def money(value: Decimal | int | float | str | None) -> Decimal | None:
    if value is None:
        return None
    amount = value if isinstance(value, Decimal) else Decimal(str(value))
    return amount.quantize(MONEY, rounding=ROUND_HALF_UP)


def _reject(message: str) -> None:
    raise HTTPException(status_code=400, detail=message)


def normalize_commercial_fields(
    *,
    license_model: str,
    billing_cycle: str,
    custom_cycle_months: int | None,
    seat_count: int | None,
    unit_price: Decimal | None,
    period_cost: Decimal | None,
    current_period_spend: Decimal | None = None,
    budget_amount: Decimal | None = None,
    currency: str | None = "INR",
) -> dict[str, Any]:
    """Apply write rules before save. Returns normalized commercial fields."""
    model = (license_model or "").strip().upper()
    cycle = (billing_cycle or "").strip().upper()
    code = (currency or "INR").strip().upper()
    if len(code) != 3 or not code.isalpha():
        _reject("Currency must be a 3-letter ISO code")

    if seat_count is not None and seat_count < 0:
        _reject("Seat count cannot be negative")
    unit = money(unit_price)
    period = money(period_cost)
    spend = money(current_period_spend)
    budget = money(budget_amount)
    for label, amount in (
        ("Unit price", unit),
        ("Cost per billing cycle", period),
        ("Current period spend", spend),
        ("Budget amount", budget),
    ):
        if amount is not None and amount < ZERO:
            _reject(f"{label} cannot be negative")

    if cycle == "CUSTOM":
        if custom_cycle_months is None or custom_cycle_months < 1:
            _reject("Custom billing cycles require custom_cycle_months >= 1")
    elif custom_cycle_months is not None:
        _reject("custom_cycle_months is only allowed for CUSTOM billing cycles")

    usage_like = model in {"USAGE", "CONSUMPTION"}
    if usage_like:
        if seat_count is not None:
            _reject(f"{model} plans cannot have a seat count")
        if unit is not None:
            _reject(f"{model} plans cannot have a unit price")
        return {
            "license_model": model,
            "billing_cycle": cycle,
            "custom_cycle_months": custom_cycle_months if cycle == "CUSTOM" else None,
            "seat_count": None,
            "unit_price": None,
            "period_cost": period,
            "current_period_spend": spend,
            "budget_amount": budget,
            "currency": code,
        }

    seat_priced = model in SEAT_QUANTITY_MODELS or (
        model == "ORGANIZATION" and seat_count is not None
    )

    if seat_count is None:
        if unit is not None:
            _reject("Unit price requires a seat count")
    elif seat_priced or model in {"ORGANIZATION", "PERPETUAL"} or cycle in {
        "ONE_TIME"
    }:
        if unit is not None and seat_count is not None:
            expected = money(unit * Decimal(seat_count))
            if period is None:
                period = expected
            elif period != expected:
                _reject(
                    "period_cost must equal unit_price × seat_count when both prices are set"
                )
        elif unit is None and period is not None and seat_count > 0:
            unit = money(period / Decimal(seat_count))
        elif unit is not None and period is None and seat_count is not None:
            period = money(unit * Decimal(seat_count))

    return {
        "license_model": model,
        "billing_cycle": cycle,
        "custom_cycle_months": custom_cycle_months if cycle == "CUSTOM" else None,
        "seat_count": seat_count,
        "unit_price": unit,
        "period_cost": period,
        "current_period_spend": spend,
        "budget_amount": budget,
        "currency": code,
    }


def months_in_cycle(billing_cycle: str, custom_cycle_months: int | None = None) -> int | None:
    cycle = (billing_cycle or "").upper()
    if cycle in CYCLE_MONTHS:
        return CYCLE_MONTHS[cycle]
    if cycle == "CUSTOM":
        if custom_cycle_months is None or custom_cycle_months < 1:
            return None
        return int(custom_cycle_months)
    return None


def monthly_recurring(
    period_cost: Decimal | None,
    billing_cycle: str,
    custom_cycle_months: int | None = None,
    *,
    license_model: str | None = None,
) -> Decimal | None:
    cycle = (billing_cycle or "").upper()
    model = (license_model or "").upper()
    if cycle in {"ONE_TIME", "USAGE"} or model == "PERPETUAL":
        return None
    amount = money(period_cost)
    months = months_in_cycle(cycle, custom_cycle_months)
    if amount is None or months is None:
        return None
    return money(amount / Decimal(months))


def annualized_recurring(
    period_cost: Decimal | None,
    billing_cycle: str,
    custom_cycle_months: int | None = None,
    *,
    license_model: str | None = None,
) -> Decimal | None:
    """Yearly recurring cost, worked out from the full period cost.

    Multiplying the rounded monthly figure by 12 drifts: a 40,000 yearly plan is 3,333.33 a
    month, and 12 x 3,333.33 is 39,999.96. Plans that have no monthly figure have none here.
    """
    if monthly_recurring(period_cost, billing_cycle, custom_cycle_months, license_model=license_model) is None:
        return None
    months = months_in_cycle(billing_cycle, custom_cycle_months)
    return money(money(period_cost) * Decimal(12) / Decimal(months))


def cost_per_seat_per_period(
    unit_price: Decimal | None,
    period_cost: Decimal | None,
    seat_count: int | None,
) -> Decimal | None:
    unit = money(unit_price)
    if unit is not None:
        return unit
    period = money(period_cost)
    if period is not None and seat_count is not None and seat_count > 0:
        return money(period / Decimal(seat_count))
    return None


def one_time_expenditure(
    period_cost: Decimal | None,
    billing_cycle: str,
    license_model: str,
) -> Decimal | None:
    if (billing_cycle or "").upper() == "ONE_TIME" or (license_model or "").upper() == "PERPETUAL":
        return money(period_cost)
    return None


def unused_seats(seat_count: int | None, open_allocated_quantity: int) -> int | None:
    if seat_count is None:
        return None
    return seat_count - open_allocated_quantity


def unused_monthly_cost(
    *,
    seat_count: int | None,
    unused: int | None,
    monthly: Decimal | None,
    period_cost: Decimal | None,
) -> Decimal | None:
    if seat_count is None:
        return None
    if seat_count == 0:
        amount = money(period_cost)
        if amount is None or amount == ZERO:
            return ZERO
        return None
    if unused is None or monthly is None:
        return None
    return money(Decimal(unused) * (monthly / Decimal(seat_count)))


def usage_spend(
    current_period_spend: Decimal | None,
    budget_amount: Decimal | None,
) -> dict[str, Any]:
    actual = money(current_period_spend)
    budget = money(budget_amount)
    if actual is not None:
        return {
            "actual_usage_spend": actual,
            "estimated_usage_spend": None,
            "spend_basis": "ACTUAL",
        }
    if budget is not None:
        return {
            "actual_usage_spend": None,
            "estimated_usage_spend": budget,
            "spend_basis": "BUDGET",
        }
    return {
        "actual_usage_spend": None,
        "estimated_usage_spend": None,
        "spend_basis": "NONE",
    }


def derived_costs(
    *,
    license_model: str,
    billing_cycle: str,
    custom_cycle_months: int | None,
    unit_price: Decimal | None,
    period_cost: Decimal | None,
    seat_count: int | None,
    current_period_spend: Decimal | None,
    budget_amount: Decimal | None,
    open_allocated_quantity: int = 0,
) -> dict[str, Any]:
    monthly = monthly_recurring(
        period_cost,
        billing_cycle,
        custom_cycle_months,
        license_model=license_model,
    )
    unused = unused_seats(seat_count, open_allocated_quantity)
    spend = usage_spend(current_period_spend, budget_amount)
    return {
        "months_in_cycle": months_in_cycle(billing_cycle, custom_cycle_months),
        "monthly_recurring": monthly,
        "annualized_recurring": annualized_recurring(
            period_cost,
            billing_cycle,
            custom_cycle_months,
            license_model=license_model,
        ),
        "cost_per_seat_per_period": cost_per_seat_per_period(
            unit_price, period_cost, seat_count
        ),
        "one_time_expenditure": one_time_expenditure(
            period_cost, billing_cycle, license_model
        ),
        "unused_seats": unused,
        "unused_monthly_cost": unused_monthly_cost(
            seat_count=seat_count,
            unused=unused,
            monthly=monthly,
            period_cost=period_cost,
        ),
        "committed_period_cost": money(period_cost),
        **spend,
    }


def empty_currency_totals() -> dict[str, Any]:
    return {
        "monthly_recurring": ZERO,
        "annualized_recurring": ZERO,
        "one_time": ZERO,
        "actual_usage": ZERO,
        "budget": ZERO,
        "unused_monthly": ZERO,
        "omitted_unknown_price_count": 0,
        "subscription_count": 0,
    }


def accumulate_currency_totals(
    by_currency: dict[str, dict[str, Any]],
    *,
    currency: str,
    derived: dict[str, Any],
    budget_amount: Decimal | None = None,
) -> None:
    """Accumulate per-currency totals. Actual and budget are never combined."""
    bucket = by_currency.setdefault(currency, empty_currency_totals())
    bucket["subscription_count"] += 1
    monthly = derived.get("monthly_recurring")
    if monthly is None:
        bucket["omitted_unknown_price_count"] += 1
    else:
        bucket["monthly_recurring"] = money(bucket["monthly_recurring"] + monthly) or ZERO
        annual = derived.get("annualized_recurring") or ZERO
        bucket["annualized_recurring"] = money(bucket["annualized_recurring"] + annual) or ZERO
    one_time = derived.get("one_time_expenditure")
    if one_time is not None:
        bucket["one_time"] = money(bucket["one_time"] + one_time) or ZERO
    actual = derived.get("actual_usage_spend")
    if actual is not None:
        bucket["actual_usage"] = money(bucket["actual_usage"] + actual) or ZERO
    budget = money(budget_amount)
    if budget is not None:
        bucket["budget"] = money(bucket["budget"] + budget) or ZERO
    unused = derived.get("unused_monthly_cost")
    if unused is not None:
        bucket["unused_monthly"] = money(bucket["unused_monthly"] + unused) or ZERO


def serialize_money(value: Decimal | None) -> str | None:
    if value is None:
        return None
    return f"{money(value):.2f}"
