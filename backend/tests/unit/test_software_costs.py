"""Software cost formulas and write-time money rules. No database."""

from __future__ import annotations

from decimal import Decimal

import pytest
from fastapi import HTTPException

from app.services.software_costs import (
    accumulate_currency_totals,
    annualized_recurring,
    cost_per_seat_per_period,
    derived_costs,
    money,
    monthly_recurring,
    months_in_cycle,
    normalize_commercial_fields,
    unused_monthly_cost,
    usage_spend,
)

D = Decimal


def _derive(**overrides):
    base = dict(
        license_model="PER_USER",
        billing_cycle="MONTHLY",
        custom_cycle_months=None,
        unit_price=None,
        period_cost=D("100.00"),
        seat_count=10,
        current_period_spend=None,
        budget_amount=None,
        open_allocated_quantity=0,
    )
    base.update(overrides)
    return derived_costs(**base)


def _normalize(**overrides):
    base = dict(
        license_model="PER_USER",
        billing_cycle="MONTHLY",
        custom_cycle_months=None,
        seat_count=None,
        unit_price=None,
        period_cost=None,
    )
    base.update(overrides)
    return normalize_commercial_fields(**base)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("cycle", "cost", "monthly", "annual"),
    [
        ("MONTHLY", "120.00", "120.00", "1440.00"),
        ("QUARTERLY", "300.00", "100.00", "1200.00"),
        ("HALF_YEARLY", "600.00", "100.00", "1200.00"),
        ("ANNUAL", "1200.00", "100.00", "1200.00"),
    ],
)
def test_monthly_and_annualized_for_each_fixed_cycle(cycle, cost, monthly, annual):
    result = _derive(billing_cycle=cycle, period_cost=D(cost))
    assert result["monthly_recurring"] == D(monthly)
    assert result["annualized_recurring"] == D(annual)


@pytest.mark.unit
def test_custom_cycle_uses_custom_months():
    result = _derive(billing_cycle="CUSTOM", custom_cycle_months=4, period_cost=D("400.00"))
    assert result["months_in_cycle"] == 4
    assert result["monthly_recurring"] == D("100.00")
    assert result["annualized_recurring"] == D("1200.00")


@pytest.mark.unit
def test_custom_cycle_without_months_has_no_monthly_value():
    assert months_in_cycle("CUSTOM", None) is None
    assert months_in_cycle("CUSTOM", 0) is None
    assert monthly_recurring(D("100"), "CUSTOM", None) is None


@pytest.mark.unit
def test_one_time_is_an_expenditure_not_recurring():
    result = _derive(billing_cycle="ONE_TIME", period_cost=D("5000.00"))
    assert result["monthly_recurring"] is None
    assert result["annualized_recurring"] is None
    assert result["one_time_expenditure"] == D("5000.00")


@pytest.mark.unit
def test_perpetual_is_excluded_from_monthly_recurring():
    result = _derive(license_model="PERPETUAL", billing_cycle="MONTHLY", period_cost=D("900.00"))
    assert result["monthly_recurring"] is None
    assert result["annualized_recurring"] is None
    assert result["one_time_expenditure"] == D("900.00")


@pytest.mark.unit
def test_usage_cycle_is_not_annualized():
    result = _derive(
        license_model="USAGE",
        billing_cycle="USAGE",
        seat_count=None,
        period_cost=D("250.00"),
    )
    assert result["monthly_recurring"] is None
    assert result["annualized_recurring"] is None
    assert result["committed_period_cost"] == D("250.00")


@pytest.mark.unit
def test_missing_price_is_unknown_not_zero():
    result = _derive(period_cost=None)
    assert result["monthly_recurring"] is None
    assert result["committed_period_cost"] is None
    assert result["unused_monthly_cost"] is None


@pytest.mark.unit
def test_seat_price_must_equal_period_cost_when_both_are_sent():
    ok = _normalize(seat_count=5, unit_price=D("10.00"), period_cost=D("50.00"))
    assert ok["period_cost"] == D("50.00")
    with pytest.raises(HTTPException) as raised:
        _normalize(seat_count=5, unit_price=D("10.00"), period_cost=D("60.00"))
    assert raised.value.status_code == 400
    assert "period_cost must equal" in raised.value.detail


@pytest.mark.unit
def test_unit_price_alone_sets_period_cost():
    result = _normalize(seat_count=4, unit_price=D("12.50"))
    assert result["period_cost"] == D("50.00")


@pytest.mark.unit
def test_period_cost_alone_sets_unit_price_when_seats_positive():
    result = _normalize(seat_count=3, period_cost=D("100.00"))
    assert result["unit_price"] == D("33.33")
    assert result["period_cost"] == D("100.00")


@pytest.mark.unit
def test_zero_seats_keep_period_cost_and_derive_no_unit_price():
    result = _normalize(seat_count=0, period_cost=D("100.00"))
    assert result["unit_price"] is None
    assert result["period_cost"] == D("100.00")


@pytest.mark.unit
def test_unit_price_without_seats_is_rejected():
    with pytest.raises(HTTPException) as raised:
        _normalize(seat_count=None, unit_price=D("10.00"))
    assert raised.value.status_code == 400


@pytest.mark.unit
@pytest.mark.parametrize("model", ["USAGE", "CONSUMPTION"])
def test_usage_models_reject_seats_and_unit_price(model):
    with pytest.raises(HTTPException):
        _normalize(license_model=model, billing_cycle="USAGE", seat_count=5)
    with pytest.raises(HTTPException):
        _normalize(license_model=model, billing_cycle="USAGE", unit_price=D("1.00"))
    ok = _normalize(license_model=model, billing_cycle="USAGE", period_cost=D("75.00"))
    assert ok["seat_count"] is None
    assert ok["unit_price"] is None
    assert ok["period_cost"] == D("75.00")


@pytest.mark.unit
def test_negative_money_and_seats_are_rejected():
    for field in ("unit_price", "period_cost", "current_period_spend", "budget_amount"):
        with pytest.raises(HTTPException):
            _normalize(seat_count=2, **{field: D("-1.00")})
    with pytest.raises(HTTPException):
        _normalize(seat_count=-1)


@pytest.mark.unit
def test_currency_must_be_three_letters_and_is_upper_cased():
    assert _normalize(currency="usd")["currency"] == "USD"
    for bad in ("US", "USDX", "12A"):
        with pytest.raises(HTTPException):
            _normalize(currency=bad)


@pytest.mark.unit
def test_custom_cycle_requires_months_and_other_cycles_reject_them():
    with pytest.raises(HTTPException):
        _normalize(billing_cycle="CUSTOM")
    with pytest.raises(HTTPException):
        _normalize(billing_cycle="MONTHLY", custom_cycle_months=3)
    assert _normalize(billing_cycle="CUSTOM", custom_cycle_months=2)["custom_cycle_months"] == 2


@pytest.mark.unit
def test_money_rounds_half_up_to_cents():
    assert money("1.005") == D("1.01")
    assert money(D("2.004")) == D("2.00")
    assert money(None) is None


@pytest.mark.unit
def test_unused_cost_comes_from_the_period_total_not_period_cost_times_seats():
    # 10 seats, 100.00 per month in total, 4 in use: 6 unused seats cost 6 x 10.00.
    result = _derive(period_cost=D("100.00"), seat_count=10, open_allocated_quantity=4)
    assert result["unused_seats"] == 6
    assert result["unused_monthly_cost"] == D("60.00")


@pytest.mark.unit
def test_unused_cost_for_zero_seats():
    free = _derive(seat_count=0, period_cost=None)
    assert free["unused_seats"] == 0
    assert free["unused_monthly_cost"] == D("0.00")
    zero_price = _derive(seat_count=0, period_cost=D("0.00"))
    assert zero_price["unused_monthly_cost"] == D("0.00")
    priced = _derive(seat_count=0, period_cost=D("100.00"))
    assert priced["unused_seats"] == 0
    assert priced["unused_monthly_cost"] is None


@pytest.mark.unit
def test_unlimited_plans_have_no_unused_figures():
    result = _derive(seat_count=None, open_allocated_quantity=7)
    assert result["unused_seats"] is None
    assert result["unused_monthly_cost"] is None
    assert unused_monthly_cost(seat_count=None, unused=None, monthly=D("1"), period_cost=D("1")) is None


@pytest.mark.unit
def test_cost_per_seat_prefers_unit_price():
    assert cost_per_seat_per_period(D("9.00"), D("100.00"), 10) == D("9.00")
    assert cost_per_seat_per_period(None, D("100.00"), 8) == D("12.50")
    assert cost_per_seat_per_period(None, D("100.00"), 0) is None
    assert cost_per_seat_per_period(None, None, 5) is None


@pytest.mark.unit
def test_actual_spend_is_preferred_over_budget():
    both = usage_spend(D("40.00"), D("100.00"))
    assert both["spend_basis"] == "ACTUAL"
    assert both["actual_usage_spend"] == D("40.00")
    assert both["estimated_usage_spend"] is None


@pytest.mark.unit
def test_budget_is_only_an_estimate():
    only_budget = usage_spend(None, D("100.00"))
    assert only_budget["spend_basis"] == "BUDGET"
    assert only_budget["actual_usage_spend"] is None
    assert only_budget["estimated_usage_spend"] == D("100.00")
    assert usage_spend(None, None)["spend_basis"] == "NONE"
    # A real zero is actual spend, not "missing".
    assert usage_spend(D("0.00"), D("100.00"))["spend_basis"] == "ACTUAL"


@pytest.mark.unit
def test_committed_cost_is_separate_from_usage_spend():
    result = _derive(
        license_model="USAGE",
        billing_cycle="USAGE",
        seat_count=None,
        period_cost=D("500.00"),
        current_period_spend=D("120.00"),
        budget_amount=D("900.00"),
    )
    assert result["committed_period_cost"] == D("500.00")
    assert result["actual_usage_spend"] == D("120.00")
    assert result["estimated_usage_spend"] is None


@pytest.mark.unit
def test_currencies_are_never_mixed_in_totals():
    totals: dict = {}
    inr = _derive(period_cost=D("100.00"))
    usd = _derive(period_cost=D("10.00"))
    accumulate_currency_totals(totals, currency="INR", derived=inr)
    accumulate_currency_totals(totals, currency="INR", derived=inr)
    accumulate_currency_totals(totals, currency="USD", derived=usd)

    assert set(totals) == {"INR", "USD"}
    assert totals["INR"]["monthly_recurring"] == D("200.00")
    assert totals["USD"]["monthly_recurring"] == D("10.00")
    assert totals["INR"]["annualized_recurring"] == D("2400.00")
    assert totals["INR"]["subscription_count"] == 2


@pytest.mark.unit
def test_totals_skip_unknown_prices_and_count_them():
    totals: dict = {}
    accumulate_currency_totals(totals, currency="INR", derived=_derive(period_cost=D("50.00")))
    accumulate_currency_totals(totals, currency="INR", derived=_derive(period_cost=None))
    bucket = totals["INR"]
    assert bucket["monthly_recurring"] == D("50.00")
    assert bucket["omitted_unknown_price_count"] == 1
    assert bucket["subscription_count"] == 2


@pytest.mark.unit
def test_actual_and_budget_totals_stay_separate():
    totals: dict = {}
    usage = _derive(
        license_model="USAGE",
        billing_cycle="USAGE",
        seat_count=None,
        period_cost=None,
        current_period_spend=D("30.00"),
        budget_amount=D("100.00"),
    )
    budget_only = _derive(
        license_model="CONSUMPTION",
        billing_cycle="USAGE",
        seat_count=None,
        period_cost=None,
        budget_amount=D("70.00"),
    )
    accumulate_currency_totals(totals, currency="INR", derived=usage, budget_amount=D("100.00"))
    accumulate_currency_totals(totals, currency="INR", derived=budget_only, budget_amount=D("70.00"))
    assert totals["INR"]["actual_usage"] == D("30.00")
    assert totals["INR"]["budget"] == D("170.00")


@pytest.mark.unit
def test_one_time_totals_are_summed_per_currency():
    totals: dict = {}
    one = _derive(billing_cycle="ONE_TIME", period_cost=D("1000.00"))
    accumulate_currency_totals(totals, currency="USD", derived=one)
    accumulate_currency_totals(totals, currency="INR", derived=one)
    assert totals["USD"]["one_time"] == D("1000.00")
    assert totals["INR"]["one_time"] == D("1000.00")
    assert totals["USD"]["monthly_recurring"] == D("0")


@pytest.mark.unit
def test_annualized_helper_handles_missing_and_non_recurring_prices():
    assert annualized_recurring(None, "ANNUAL") is None
    assert annualized_recurring(D("100.00"), "CUSTOM", None) is None
    assert annualized_recurring(D("100.00"), "ONE_TIME") is None
    assert annualized_recurring(D("100.00"), "MONTHLY", license_model="PERPETUAL") is None
    assert annualized_recurring(D("100.00"), "MONTHLY") == D("1200.00")


@pytest.mark.unit
@pytest.mark.parametrize(
    ("cycle", "months", "cost", "monthly", "annual"),
    [
        # The monthly figure rounds to 3,333.33, but the year is still the full 40,000.
        ("ANNUAL", None, "40000.00", "3333.33", "40000.00"),
        ("QUARTERLY", None, "10000.00", "3333.33", "40000.00"),
        ("CUSTOM", 18, "60000.00", "3333.33", "40000.00"),
        ("HALF_YEARLY", None, "1000.00", "166.67", "2000.00"),
        # A monthly bill of 3,333.33 really is 39,999.96 a year.
        ("MONTHLY", None, "3333.33", "3333.33", "39999.96"),
    ],
)
def test_annualized_comes_from_the_period_cost_not_the_rounded_month(cycle, months, cost, monthly, annual):
    result = _derive(billing_cycle=cycle, custom_cycle_months=months, period_cost=D(cost))
    assert result["monthly_recurring"] == D(monthly)
    assert result["annualized_recurring"] == D(annual)
