"""AI spend: a read-only view of AI tool subscriptions already held in the Software module.

Calculations (same rules as the rest of the Software module):
- monthly cost = period cost / months in the billing cycle (annual / 12, quarterly / 3, ...)
- unused seats = seats bought - seats allocated now
- possible saving = unused seats x monthly cost per seat
Totals are kept per currency. Nothing is converted between currencies.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload, selectinload

from app.models.software import SoftwareProduct, SoftwareSubscription
from app.schemas.ai_spend import (
    AiDepartmentRow,
    AiRenewalRow,
    AiSpendSummary,
    AiToolRow,
    AiTrendPoint,
    CurrencyAmount,
)
from app.services.software import (
    _counted,
    _month_ends,
    _open_quantity_map,
    _state_at,
    list_renewals,
    subscription_out,
)
from app.services.software_costs import ZERO, money, monthly_recurring

# Category values that mean "AI tool". Compared trimmed and case-insensitive.
AI_CATEGORY = "AI"
AI_CATEGORIES = frozenset({"ai", "ai tools", "ai tool", "artificial intelligence", "generative ai", "genai", "gen ai"})
CATEGORY_CHOICES = ("AI", "Productivity", "Development", "Design", "Other")
UNASSIGNED = "Unassigned"


def is_ai_category(value: str | None) -> bool:
    return (value or "").strip().lower() in AI_CATEGORIES


def _ai_products(db: Session) -> list[SoftwareProduct]:
    return (
        db.query(SoftwareProduct)
        .filter(func.lower(func.trim(SoftwareProduct.category)).in_(AI_CATEGORIES))
        .options(
            joinedload(SoftwareProduct.vendor),
            selectinload(SoftwareProduct.subscriptions).selectinload(SoftwareSubscription.cost_changes),
        )
        .order_by(SoftwareProduct.name)
        .all()
    )


@dataclass
class _Line:
    product: SoftwareProduct
    sub: SoftwareSubscription
    department: str
    monthly: Decimal | None
    seats: int | None
    used: int
    unused: int | None
    saving: Decimal | None
    renewal: date | None
    counted: bool


@dataclass
class _Bucket:
    monthly: Decimal = ZERO
    saving: Decimal = ZERO
    unpriced: int = 0
    plans: int = 0
    seats: int = 0
    seats_known: bool = False
    used: int = 0
    unused: int = 0
    unused_known: bool = False
    departments: set[str] = field(default_factory=set)
    products: set[int] = field(default_factory=set)
    renewal: date | None = None


def _lines(db: Session, today: date) -> list[_Line]:
    products = _ai_products(db)
    sub_ids = [s.id for p in products for s in p.subscriptions]
    open_map = _open_quantity_map(db, sub_ids) if sub_ids else {}
    lines: list[_Line] = []
    for product in products:
        for sub in product.subscriptions:
            out = subscription_out(sub, open_map.get(sub.id, 0), today)
            department = (sub.cost_owner_department or product.department or "").strip() or UNASSIGNED
            lines.append(
                _Line(
                    product=product,
                    sub=sub,
                    department=department,
                    monthly=out.monthly_recurring,
                    seats=sub.seat_count,
                    used=out.open_allocated_quantity,
                    unused=out.unused_seats,
                    saving=out.unused_monthly_cost,
                    renewal=sub.renewal_date if out.renewal_state in {"DUE", "UPCOMING"} else None,
                    counted=_counted(product, out),
                )
            )
    return lines


def _add(bucket: _Bucket, line: _Line) -> None:
    bucket.plans += 1
    bucket.products.add(line.product.id)
    bucket.departments.add(line.department)
    if line.monthly is None:
        bucket.unpriced += 1
    else:
        bucket.monthly = money(bucket.monthly + line.monthly) or ZERO
    if line.saving is not None and line.saving > ZERO:
        bucket.saving = money(bucket.saving + line.saving) or ZERO
    if line.seats is not None:
        bucket.seats += line.seats
        bucket.seats_known = True
    bucket.used += line.used
    if line.unused is not None:
        bucket.unused += max(line.unused, 0)
        bucket.unused_known = True
    if line.renewal and (bucket.renewal is None or line.renewal < bucket.renewal):
        bucket.renewal = line.renewal


def _first_seen(product: SoftwareProduct) -> date | None:
    days = [s.onboarded_on for s in product.subscriptions if s.onboarded_on]
    if days:
        return min(days)
    created = [s.created_at.date() for s in product.subscriptions if s.created_at]
    if product.created_at:
        created.append(product.created_at.date())
    return min(created) if created else None


def summary(db: Session, today: date | None = None) -> AiSpendSummary:
    today = today or date.today()
    lines = [line for line in _lines(db, today) if line.counted]
    by_currency: dict[str, _Bucket] = defaultdict(_Bucket)
    total = _Bucket()
    for line in lines:
        _add(by_currency[line.sub.currency], line)
        _add(total, line)
    products = {line.product.id: line.product for line in lines}
    added = sum(
        1
        for product in products.values()
        if (first := _first_seen(product)) is not None and (first.year, first.month) == (today.year, today.month)
    )
    return AiSpendSummary(
        as_of=today,
        totals=[
            CurrencyAmount(
                currency=code,
                monthly=bucket.monthly,
                annual=money(bucket.monthly * 12) or ZERO,
                possible_saving_monthly=bucket.saving,
                unpriced_plans=bucket.unpriced,
            )
            for code, bucket in sorted(by_currency.items(), key=lambda kv: (kv[0] != "INR", kv[0]))
        ],
        active_tools=len(products),
        tools_added_this_month=added,
        active_plans=len(lines),
        seats_bought=total.seats,
        seats_used=total.used,
        unused_seats=total.unused,
        renewals_due_30_days=len(renewals(db, within_days=30)),
    )


def by_tool(db: Session, today: date | None = None) -> list[AiToolRow]:
    today = today or date.today()
    buckets: dict[tuple[int, str], _Bucket] = defaultdict(_Bucket)
    names: dict[int, SoftwareProduct] = {}
    for line in _lines(db, today):
        if not line.counted:
            continue
        names[line.product.id] = line.product
        _add(buckets[(line.product.id, line.sub.currency)], line)
    rows = [
        AiToolRow(
            product_id=product_id,
            product_name=names[product_id].name,
            vendor_name=names[product_id].vendor.name if names[product_id].vendor else None,
            departments=sorted(bucket.departments),
            currency=currency,
            plan_count=bucket.plans,
            seats_bought=bucket.seats if bucket.seats_known else None,
            seats_used=bucket.used,
            unused_seats=bucket.unused if bucket.unused_known else None,
            monthly_cost=bucket.monthly,
            annual_cost=money(bucket.monthly * 12) or ZERO,
            possible_saving_monthly=bucket.saving,
            next_renewal_date=bucket.renewal,
            onboarded_on=_first_seen(names[product_id]),
            unpriced_plans=bucket.unpriced,
        )
        for (product_id, currency), bucket in buckets.items()
    ]
    rows.sort(key=lambda r: (r.currency != "INR", -r.monthly_cost, r.product_name.lower()))
    return rows


def by_department(db: Session, today: date | None = None) -> list[AiDepartmentRow]:
    today = today or date.today()
    buckets: dict[tuple[str, str], _Bucket] = defaultdict(_Bucket)
    for line in _lines(db, today):
        if line.counted:
            _add(buckets[(line.department, line.sub.currency)], line)
    rows = [
        AiDepartmentRow(
            department=department,
            currency=currency,
            tool_count=len(bucket.products),
            seats_bought=bucket.seats,
            seats_used=bucket.used,
            monthly_cost=bucket.monthly,
            annual_cost=money(bucket.monthly * 12) or ZERO,
        )
        for (department, currency), bucket in buckets.items()
    ]
    rows.sort(key=lambda r: (r.currency != "INR", -r.monthly_cost, r.department.lower()))
    return rows


def trend(db: Session, today: date | None = None, months: int = 12) -> list[AiTrendPoint]:
    """Monthly recurring AI spend at the end of each month, from the stored cost history."""
    today = today or date.today()
    lines = [line for line in _lines(db, today) if line.counted]
    points: list[AiTrendPoint] = []
    for when in _month_ends(today, months):
        totals: dict[str, Decimal] = {}
        for line in lines:
            sub = line.sub
            started = sub.onboarded_on or sub.start_date or (sub.created_at.date() if sub.created_at else None)
            if started is not None and started > when:
                continue
            changes = sorted(sub.cost_changes, key=lambda c: (c.created_at, c.id))
            state = _state_at(sub, changes, when)
            monthly = monthly_recurring(
                state["period_cost"],
                state["billing_cycle"],
                state["custom_cycle_months"],
                license_model=sub.license_model,
            )
            if monthly is None:
                continue
            totals[state["currency"]] = money(totals.get(state["currency"], ZERO) + monthly) or ZERO
        points.append(AiTrendPoint(month=when.strftime("%Y-%m"), monthly_by_currency=totals))
    return points


def renewals(db: Session, within_days: int = 30) -> list[AiRenewalRow]:
    ai_ids = {
        pid
        for (pid,) in db.query(SoftwareProduct.id).filter(
            func.lower(func.trim(SoftwareProduct.category)).in_(AI_CATEGORIES)
        )
    }
    return [
        AiRenewalRow(
            subscription_id=row.subscription_id,
            product_id=row.product_id,
            product_name=row.product_name,
            plan_name=row.plan_name,
            vendor_name=row.vendor_name,
            currency=row.currency,
            period_cost=row.period_cost,
            renewal_date=row.renewal_date,
            days_until_renewal=row.days_until_renewal,
            auto_renew=row.auto_renew,
            renewal_state=row.renewal_state,
        )
        for row in list_renewals(db, within_days=within_days)
        if row.product_id in ai_ids
    ]
