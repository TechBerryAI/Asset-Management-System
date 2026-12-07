"""AI spend: a read-only view of AI tool subscriptions already held in the Software module.

Nothing is entered here. IT or Operations records the tool under Subscriptions (category AI),
and what a usage-based plan was billed under that plan's "Monthly usage". Business rules:

1. Three measures are kept apart and never presented as one thing: "Monthly contracted" (the
   fixed recurring cost of plans, period cost / months in the billing cycle), "Actual usage"
   (what usage-based plans were recorded as billed for the month) and "One-time AI charges"
   (purchases dated in the month). A "Combined total this month" is returned for reference
   only: the plain sum of those three, never called "actual".
2. Usage and API plans have their own figure: what was recorded as billed for the month. A
   plan that has no entry for the month but has a monthly budget shows the budget on its own
   line ("not reported"); a budget is never added to actual spend. Recorded usage is real
   spend, so it counts whatever the plan's status is.
3. One-time and perpetual purchases are listed separately, dated by the plan's start date, and
   are never folded into the monthly figures.
4. Only Active and Renewing plans count towards contracted totals, seats and savings. Trial,
   Pending and Suspended plans are listed apart until they are Active.
5. Totals are kept per currency. Nothing is converted.
6. The trend keeps a cancelled, expired or archived plan in the months before it ended.
7. A plan has one cost-owner department (falling back to the product's department).
8. A tool is an AI tool when its category is AI (trimmed, case-insensitive).
9. Alerts are shown on screen only: renewals due, new AI tools, unused seats, usage over its
   budget and usage not yet entered.

Calculations (same rules as the rest of the Software module):
- monthly cost = period cost / months in the billing cycle (annual / 12, quarterly / 3, ...)
- yearly cost = period cost x 12 / months in the cycle, added up per plan (not the rounded
  monthly total x 12, which drifts by a few paise)
- unused seats = seats bought - seats allocated now
- possible saving = unused seats x monthly cost per seat
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload, selectinload

from app.models.software import SoftwareHistory, SoftwareProduct, SoftwareSubscription
from app.schemas.ai_spend import (
    AiAlert,
    AiDepartmentRow,
    AiNotCountedRow,
    AiOneTimeRow,
    AiRenewalRow,
    AiSpendSummary,
    AiToolRow,
    AiTrendPoint,
    AiUsageRow,
    CurrencyAmount,
)
from app.services.software import (
    UNUSED_SEAT_WARNING_RATIO,
    _month_ends,
    _open_quantity_map,
    _state_at,
    list_renewals,
    subscription_out,
)
from app.services.software_costs import ZERO, money, monthly_recurring
from app.services.software_usage import is_usage_plan, month_key, month_start, previous_month

# Category values that mean "AI tool". Compared trimmed and case-insensitive.
AI_CATEGORY = "AI"
AI_CATEGORIES = frozenset({"ai", "ai tools", "ai tool", "artificial intelligence", "generative ai", "genai", "gen ai"})
CATEGORY_CHOICES = ("AI", "Productivity", "Development", "Design", "Other")
UNASSIGNED = "Unassigned"

# Effective statuses (see software_health) that count towards the contracted totals.
COUNTED_STATUSES = frozenset({"ACTIVE", "RENEWING"})
# Listed apart until they are Active.
NOT_COUNTED_YET = frozenset({"TRIAL", "PENDING", "SUSPENDED"})
ENDED_STATUSES = frozenset({"CANCELLED", "EXPIRED", "ARCHIVED"})
# A one-time purchase that has not started is not spend yet.
NOT_STARTED = frozenset({"TRIAL", "PENDING"})
NEW_TOOL_DAYS = 30
RENEWAL_ALERT_DAYS = 30
URGENT_RENEWAL_DAYS = 7


def is_ai_category(value: str | None) -> bool:
    return (value or "").strip().lower() in AI_CATEGORIES


def _ai_products(db: Session) -> list[SoftwareProduct]:
    return (
        db.query(SoftwareProduct)
        .filter(func.lower(func.trim(SoftwareProduct.category)).in_(AI_CATEGORIES))
        .options(
            joinedload(SoftwareProduct.vendor),
            selectinload(SoftwareProduct.subscriptions).selectinload(SoftwareSubscription.cost_changes),
            selectinload(SoftwareProduct.subscriptions).selectinload(SoftwareSubscription.usage_entries),
        )
        .order_by(SoftwareProduct.name)
        .all()
    )


@dataclass
class _Line:
    product: SoftwareProduct
    sub: SoftwareSubscription
    department: str
    status: str  # effective status
    monthly: Decimal | None
    annual: Decimal | None
    seats: int | None
    used: int
    unused: int | None
    saving: Decimal | None
    renewal: date | None
    counted: bool
    usage_plan: bool
    usage_month: Decimal | None
    usage_last_month: Decimal | None
    budget: Decimal | None
    one_time: Decimal | None
    ended_on: date | None


@dataclass
class _Bucket:
    monthly: Decimal = ZERO
    annual: Decimal = ZERO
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
    usage: Decimal = ZERO
    budget_only: Decimal = ZERO
    one_time_month: Decimal = ZERO
    one_time_year: Decimal = ZERO


def _ended_dates(db: Session, product_ids: list[int]) -> dict[int, date]:
    """When each plan was last cancelled, expired or archived, from the software history."""
    if not product_ids:
        return {}
    rows = (
        db.query(SoftwareHistory)
        .filter(SoftwareHistory.product_id.in_(product_ids), SoftwareHistory.action.in_(("UPDATED", "ARCHIVED")))
        .all()
    )
    ends: dict[int, date] = {}
    for row in rows:
        meta = row.metadata_json or {}
        when = row.event_date or (row.created_at.date() if row.created_at else None)
        if when is None:
            continue
        targets: list[int] = []
        status = (meta.get("changed") or {}).get("status")
        if isinstance(status, (list, tuple)) and len(status) == 2 and status[1] in ENDED_STATUSES and row.subscription_id:
            targets.append(row.subscription_id)
        targets.extend(int(sid) for sid in meta.get("subscription_ids") or [])
        for sid in targets:
            ends[sid] = max(ends.get(sid, when), when)
    return ends


def _ended_on(sub: SoftwareSubscription, effective: str, recorded: dict[int, date]) -> date | None:
    """The last day a cancelled, expired or archived plan was in force."""
    if sub.cancellation_effective_date:
        return sub.cancellation_effective_date
    if effective == "EXPIRED" and sub.renewal_date:
        return sub.renewal_date
    if sub.id in recorded:
        return recorded[sub.id]
    return sub.updated_at.date() if sub.updated_at else None


def _lines(db: Session, today: date) -> list[_Line]:
    products = _ai_products(db)
    sub_ids = [s.id for p in products for s in p.subscriptions]
    open_map = _open_quantity_map(db, sub_ids) if sub_ids else {}
    recorded_ends = _ended_dates(db, [p.id for p in products])
    this_month = month_start(today)
    last_month = previous_month(this_month)
    lines: list[_Line] = []
    for product in products:
        for sub in product.subscriptions:
            out = subscription_out(sub, open_map.get(sub.id, 0), today)
            by_month = {entry.period: entry.amount for entry in sub.usage_entries}
            ended = product.status == "ARCHIVED" or out.effective_status in ENDED_STATUSES
            lines.append(
                _Line(
                    product=product,
                    sub=sub,
                    department=(sub.cost_owner_department or product.department or "").strip() or UNASSIGNED,
                    status=out.effective_status,
                    monthly=out.monthly_recurring,
                    annual=out.annualized_recurring,
                    seats=sub.seat_count,
                    used=out.open_allocated_quantity,
                    unused=out.unused_seats,
                    saving=out.unused_monthly_cost,
                    renewal=sub.renewal_date if out.renewal_state in {"DUE", "UPCOMING"} else None,
                    counted=product.status != "ARCHIVED" and out.effective_status in COUNTED_STATUSES,
                    usage_plan=is_usage_plan(sub),
                    usage_month=by_month.get(this_month),
                    usage_last_month=by_month.get(last_month),
                    budget=money(sub.budget_amount),
                    one_time=out.one_time_expenditure,
                    ended_on=_ended_on(sub, out.effective_status, recorded_ends) if ended else None,
                )
            )
    return lines


def _add(bucket: _Bucket, line: _Line) -> None:
    bucket.products.add(line.product.id)
    bucket.departments.add(line.department)
    if line.usage_month is not None:
        bucket.usage = money(bucket.usage + line.usage_month) or ZERO
    elif line.usage_plan and line.counted and line.budget is not None:
        bucket.budget_only = money(bucket.budget_only + line.budget) or ZERO
    if not line.counted:
        return
    bucket.plans += 1
    if line.monthly is not None:
        bucket.monthly = money(bucket.monthly + line.monthly) or ZERO
        bucket.annual = money(bucket.annual + (line.annual or ZERO)) or ZERO
    elif not line.usage_plan and line.one_time is None:
        bucket.unpriced += 1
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


def _one_time_applies(line: _Line, today: date) -> bool:
    """A purchase counts once it has started and is not still a trial or pending order."""
    return line.one_time is not None and line.sub.start_date <= today and line.status not in NOT_STARTED


def _not_counted(line: _Line) -> bool:
    return line.status in NOT_COUNTED_YET and line.product.status != "ARCHIVED"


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
    lines = _lines(db, today)
    counted = [line for line in lines if line.counted]
    by_currency: dict[str, _Bucket] = {}
    total = _Bucket()
    for line in lines:
        currency = line.sub.currency
        if line.counted or line.usage_month is not None:
            _add(by_currency.setdefault(currency, _Bucket()), line)
        if line.counted:
            _add(total, line)
        if _one_time_applies(line, today):
            bucket = by_currency.setdefault(currency, _Bucket())
            charged = line.sub.start_date
            if (charged.year, charged.month) == (today.year, today.month):
                bucket.one_time_month = money(bucket.one_time_month + line.one_time) or ZERO
            if charged.year == today.year:
                bucket.one_time_year = money(bucket.one_time_year + line.one_time) or ZERO
    products = {line.product.id: line.product for line in counted}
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
                annual=bucket.annual,
                possible_saving_monthly=bucket.saving,
                unpriced_plans=bucket.unpriced,
                usage_this_month=bucket.usage,
                usage_budget_not_reported=bucket.budget_only,
                one_time_this_month=bucket.one_time_month,
                one_time_this_year=bucket.one_time_year,
                combined_this_month=money(bucket.monthly + bucket.usage + bucket.one_time_month) or ZERO,
            )
            for code, bucket in sorted(by_currency.items(), key=lambda kv: (kv[0] != "INR", kv[0]))
        ],
        active_tools=len(products),
        tools_added_this_month=added,
        active_plans=len(counted),
        seats_bought=total.seats,
        seats_used=total.used,
        unused_seats=total.unused,
        renewals_due_30_days=len(renewals(db, within_days=30)),
        usage_plans=sum(1 for line in counted if line.usage_plan),
        not_counted_plans=sum(1 for line in lines if _not_counted(line)),
    )


def by_tool(db: Session, today: date | None = None) -> list[AiToolRow]:
    today = today or date.today()
    buckets: dict[tuple[int, str], _Bucket] = defaultdict(_Bucket)
    names: dict[int, SoftwareProduct] = {}
    for line in _lines(db, today):
        if not (line.counted or line.usage_month is not None):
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
            annual_cost=bucket.annual,
            usage_this_month=bucket.usage,
            possible_saving_monthly=bucket.saving,
            next_renewal_date=bucket.renewal,
            onboarded_on=_first_seen(names[product_id]),
            unpriced_plans=bucket.unpriced,
        )
        for (product_id, currency), bucket in buckets.items()
    ]
    rows.sort(key=lambda r: (r.currency != "INR", -(r.monthly_cost + r.usage_this_month), r.product_name.lower()))
    return rows


def by_department(db: Session, today: date | None = None) -> list[AiDepartmentRow]:
    today = today or date.today()
    buckets: dict[tuple[str, str], _Bucket] = defaultdict(_Bucket)
    for line in _lines(db, today):
        if line.counted or line.usage_month is not None:
            _add(buckets[(line.department, line.sub.currency)], line)
    rows = [
        AiDepartmentRow(
            department=department,
            currency=currency,
            tool_count=len(bucket.products),
            seats_bought=bucket.seats,
            seats_used=bucket.used,
            monthly_cost=bucket.monthly,
            annual_cost=bucket.annual,
            usage_this_month=bucket.usage,
        )
        for (department, currency), bucket in buckets.items()
    ]
    rows.sort(key=lambda r: (r.currency != "INR", -(r.monthly_cost + r.usage_this_month), r.department.lower()))
    return rows


def trend(db: Session, today: date | None = None, months: int = 12) -> list[AiTrendPoint]:
    """Month-end contracted cost, plus the usage recorded and the one-time purchases dated in each month.

    A plan that was cancelled, expired or archived stays in the months before it ended, so
    the past is not rewritten when a tool is dropped. Trial, pending and suspended plans are left out.
    """
    today = today or date.today()
    lines = _lines(db, today)
    usage: dict[tuple[str, str], Decimal] = defaultdict(lambda: ZERO)
    one_time: dict[tuple[str, str], Decimal] = defaultdict(lambda: ZERO)
    for line in lines:
        for entry in line.sub.usage_entries:
            key = (month_key(entry.period), entry.currency)
            usage[key] = money(usage[key] + entry.amount) or ZERO
        if _one_time_applies(line, today):
            key = (month_key(line.sub.start_date), line.sub.currency)
            one_time[key] = money(one_time[key] + line.one_time) or ZERO
    running = [
        line for line in lines if (line.counted or line.ended_on is not None) and line.sub.status not in NOT_STARTED
    ]
    points: list[AiTrendPoint] = []
    for when in _month_ends(today, months):
        label = month_key(when)
        totals: dict[str, Decimal] = {}
        for line in running:
            sub = line.sub
            started = sub.onboarded_on or sub.start_date or (sub.created_at.date() if sub.created_at else None)
            if started is not None and started > when:
                continue
            if line.ended_on is not None and line.ended_on < when:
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
        points.append(
            AiTrendPoint(
                month=label,
                monthly_by_currency=totals,
                usage_by_currency={cur: amount for (month, cur), amount in usage.items() if month == label},
                one_time_by_currency={cur: amount for (month, cur), amount in one_time.items() if month == label},
            )
        )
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


def usage_plans(db: Session, today: date | None = None) -> list[AiUsageRow]:
    """Usage and API plans with this month's and last month's recorded amount."""
    today = today or date.today()
    rows: list[AiUsageRow] = []
    for line in _lines(db, today):
        if not line.usage_plan or line.product.status == "ARCHIVED" or line.status == "ARCHIVED":
            continue
        if line.status in ENDED_STATUSES and line.usage_month is None and line.usage_last_month is None:
            continue
        recorded = [entry.period for entry in line.sub.usage_entries]
        rows.append(
            AiUsageRow(
                subscription_id=line.sub.id,
                product_id=line.product.id,
                product_name=line.product.name,
                plan_name=line.sub.plan_name,
                department=line.department,
                currency=line.sub.currency,
                status=line.status,
                this_month=line.usage_month,
                last_month=line.usage_last_month,
                budget_monthly=line.budget,
                basis="ACTUAL" if line.usage_month is not None else ("BUDGET" if line.budget is not None else "NONE"),
                over_budget=line.usage_month is not None and line.budget is not None and line.usage_month > line.budget,
                last_recorded_month=month_key(max(recorded)) if recorded else None,
            )
        )
    rows.sort(key=lambda r: (r.product_name.lower(), r.plan_name.lower()))
    return rows


def one_time_charges(db: Session, today: date | None = None) -> list[AiOneTimeRow]:
    """One-time and perpetual purchases, newest first. They are not part of the monthly figures."""
    today = today or date.today()
    rows = [
        AiOneTimeRow(
            subscription_id=line.sub.id,
            product_id=line.product.id,
            product_name=line.product.name,
            plan_name=line.sub.plan_name,
            vendor_name=line.product.vendor.name if line.product.vendor else None,
            department=line.department,
            currency=line.sub.currency,
            amount=line.one_time,
            charged_on=line.sub.start_date,
            status=line.status,
        )
        for line in _lines(db, today)
        if line.one_time is not None and line.product.status != "ARCHIVED"
    ]
    rows.sort(key=lambda r: (r.charged_on, r.product_name.lower()), reverse=True)
    return rows


def not_counted_plans(db: Session, today: date | None = None) -> list[AiNotCountedRow]:
    """Trial, pending and suspended plans: shown here until they are Active, left out of the totals."""
    today = today or date.today()
    reasons = {
        "TRIAL": "On trial. Counted once the plan is Active.",
        "PENDING": "Not started yet. Counted once the plan is Active.",
        "SUSPENDED": "Suspended. Counted again when the plan is Active.",
    }
    rows = [
        AiNotCountedRow(
            subscription_id=line.sub.id,
            product_id=line.product.id,
            product_name=line.product.name,
            plan_name=line.sub.plan_name,
            department=line.department,
            status=line.status,
            currency=line.sub.currency,
            monthly_cost=line.monthly,
            trial_end_date=line.sub.trial_end_date,
            renewal_date=line.sub.renewal_date,
            reason=reasons[line.status],
        )
        for line in _lines(db, today)
        if _not_counted(line)
    ]
    rows.sort(key=lambda r: (r.product_name.lower(), r.plan_name.lower()))
    return rows


def _money_text(currency: str, amount: Decimal) -> str:
    return f"{currency} {amount:,.2f}"


_SEVERITY_ORDER = {"critical": 0, "warning": 1, "info": 2}


def alerts(db: Session, today: date | None = None) -> list[AiAlert]:
    """On-screen flags only: nothing is emailed or stored."""
    today = today or date.today()
    lines = _lines(db, today)
    found: list[AiAlert] = []

    for row in renewals(db, within_days=RENEWAL_ALERT_DAYS):
        days = row.days_until_renewal
        if days is None:
            continue
        if days < 0:
            text = f"renewal date passed {-days} day(s) ago ({row.renewal_date}) and is not confirmed"
        elif row.auto_renew:
            text = f"renews automatically in {days} day(s) ({row.renewal_date})"
        else:
            text = f"ends in {days} day(s) ({row.renewal_date}) and will not renew on its own"
        found.append(
            AiAlert(
                kind="RENEWAL",
                severity="warning" if days <= URGENT_RENEWAL_DAYS else "info",
                product_id=row.product_id,
                product_name=row.product_name,
                subscription_id=row.subscription_id,
                plan_name=row.plan_name,
                message=f"{row.product_name} · {row.plan_name} {text}",
                currency=row.currency,
                amount=row.period_cost,
            )
        )

    new_since = today - timedelta(days=NEW_TOOL_DAYS)
    seen: set[int] = set()
    for line in lines:
        product = line.product
        if product.id in seen or product.status == "ARCHIVED":
            continue
        seen.add(product.id)
        first = _first_seen(product)
        if first is not None and first >= new_since:
            found.append(
                AiAlert(
                    kind="NEW_TOOL",
                    severity="info",
                    product_id=product.id,
                    product_name=product.name,
                    message=f"New AI tool: {product.name}, in use since {first}. Check its owner, price and seats.",
                )
            )

    for line in lines:
        if line.counted and line.seats and line.unused and line.saving is not None and line.saving > ZERO:
            if Decimal(line.unused) / Decimal(line.seats) >= UNUSED_SEAT_WARNING_RATIO:
                found.append(
                    AiAlert(
                        kind="UNUSED_SEATS",
                        severity="warning",
                        product_id=line.product.id,
                        product_name=line.product.name,
                        subscription_id=line.sub.id,
                        plan_name=line.sub.plan_name,
                        message=(
                            f"{line.product.name} · {line.sub.plan_name}: {line.unused} of {line.seats} seats unused "
                            f"(about {_money_text(line.sub.currency, line.saving)} a month)"
                        ),
                        currency=line.sub.currency,
                        amount=line.saving,
                    )
                )
        if line.usage_plan and line.usage_month is not None and line.budget is not None and line.usage_month > line.budget:
            found.append(
                AiAlert(
                    kind="BUDGET_EXCEEDED",
                    severity="critical",
                    product_id=line.product.id,
                    product_name=line.product.name,
                    subscription_id=line.sub.id,
                    plan_name=line.sub.plan_name,
                    message=(
                        f"{line.product.name} · {line.sub.plan_name}: {_money_text(line.sub.currency, line.usage_month)} "
                        f"recorded for {month_key(today)}, over the monthly budget of "
                        f"{_money_text(line.sub.currency, line.budget)}"
                    ),
                    currency=line.sub.currency,
                    amount=line.usage_month - line.budget,
                )
            )
        last = previous_month(month_start(today))
        if (
            line.usage_plan
            and line.counted
            and line.usage_last_month is None
            and month_start(line.sub.start_date) <= last
        ):
            found.append(
                AiAlert(
                    kind="USAGE_MISSING",
                    severity="info",
                    product_id=line.product.id,
                    product_name=line.product.name,
                    subscription_id=line.sub.id,
                    plan_name=line.sub.plan_name,
                    message=f"{line.product.name} · {line.sub.plan_name}: usage for {month_key(last)} has not been entered yet",
                    currency=line.sub.currency,
                )
            )

    found.sort(key=lambda a: (_SEVERITY_ORDER[a.severity], a.product_name.lower(), a.kind))
    return found
