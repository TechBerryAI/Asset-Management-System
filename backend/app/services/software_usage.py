"""Monthly usage entries for usage-based software plans (API and pay-as-you-go AI spend).

A usage-based plan has no fixed price, so what it really costs is only known once the
vendor bills it. IT or Operations types in the amount for each month. Rules:
- only usage-based plans take entries (billing cycle USAGE, or license model USAGE/CONSUMPTION);
  a seat or fixed fee belongs on its own plan
- one entry per plan per month; saving the same month again corrects it
- the amount is in the plan's currency, is never negative and never for a future month
- every record, correction and removal is written to the software history (and so the audit trail)
"""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.actor import current_actor_email
from app.models.software import SoftwareSubscription, SoftwareUsageEntry
from app.schemas.software_usage import UsageEntryIn, UsageEntryOut
from app.services.software import MAX_MONEY, _bad, _json
from app.services.software_allocations import lock_subscription
from app.services.software_costs import money
from app.services.software_history import append_software_history
from app.services.software_text import reject_secret_like

USAGE_LICENSE_MODELS = frozenset({"USAGE", "CONSUMPTION"})
_MONTH = re.compile(r"^(\d{4})-(0[1-9]|1[0-2])$")


def is_usage_plan(sub: SoftwareSubscription) -> bool:
    return (sub.billing_cycle or "").upper() == "USAGE" or (sub.license_model or "").upper() in USAGE_LICENSE_MODELS


def month_start(day: date) -> date:
    return day.replace(day=1)


def previous_month(first_of_month: date) -> date:
    return month_start(first_of_month.fromordinal(first_of_month.toordinal() - 1))


def month_key(period: date) -> str:
    return period.strftime("%Y-%m")


def parse_month(value: str) -> date:
    match = _MONTH.match((value or "").strip())
    if not match or int(match.group(1)) < 2000:
        raise _bad("Month must look like 2026-11")
    return date(int(match.group(1)), int(match.group(2)), 1)


def usage_out(row: SoftwareUsageEntry) -> UsageEntryOut:
    return UsageEntryOut(
        id=row.id,
        subscription_id=row.subscription_id,
        month=month_key(row.period),
        amount=row.amount,
        currency=row.currency,
        note=row.note,
        recorded_by=row.recorded_by,
        updated_at=row.updated_at,
    )


def list_usage(db: Session, subscription_id: int) -> list[UsageEntryOut]:
    if db.get(SoftwareSubscription, subscription_id) is None:
        raise HTTPException(status_code=404, detail="Subscription not found")
    rows = (
        db.query(SoftwareUsageEntry)
        .filter(SoftwareUsageEntry.subscription_id == subscription_id)
        .order_by(SoftwareUsageEntry.period.desc())
        .all()
    )
    return [usage_out(row) for row in rows]


def _history(
    db: Session,
    sub: SoftwareSubscription,
    *,
    operation: str,
    period: date,
    amount: Decimal | None,
    previous: Decimal | None,
    performed_by: str,
) -> None:
    label = month_key(period)
    plan = f"{sub.product.name} · {sub.plan_name}"
    if operation == "RECORDED":
        text = f"Recorded {sub.currency} {amount:.2f} of usage for {label} on {plan}"
    elif operation == "CORRECTED":
        if previous != amount:
            text = f"Corrected usage for {label} on {plan} from {sub.currency} {previous:.2f} to {sub.currency} {amount:.2f}"
        else:
            text = f"Updated the note on the {label} usage for {plan}"
    else:
        text = f"Removed the {label} usage entry ({sub.currency} {previous:.2f}) from {plan}"
    # The history table only accepts the actions it already knows; usage is an update to the plan.
    append_software_history(
        db,
        product_id=sub.product_id,
        subscription_id=sub.id,
        action="UPDATED",
        description=text,
        performed_by=performed_by,
        event_date=date.today(),
        metadata={
            "usage_entry": {
                "operation": operation,
                "month": label,
                "currency": sub.currency,
                "amount": _json(amount) if amount is not None else None,
                "previous_amount": _json(previous) if previous is not None else None,
            }
        },
        field_changes=[
            {
                "entity": "usage_entry",
                "id": sub.id,
                "field": "amount",
                "old": _json(previous) if previous is not None else None,
                "new": _json(amount) if amount is not None else None,
            }
        ],
    )


def record_usage(
    db: Session,
    subscription_id: int,
    month: str,
    body: UsageEntryIn,
    performed_by: str,
) -> UsageEntryOut:
    try:
        sub = lock_subscription(db, subscription_id)
        if sub.status == "ARCHIVED" or sub.product.status == "ARCHIVED":
            raise _bad("Usage cannot be recorded on an archived plan")
        if not is_usage_plan(sub):
            raise _bad(
                "Monthly usage can only be recorded on a usage-based plan. "
                "Add the pay-as-you-go part of this product as its own usage plan."
            )
        period = parse_month(month)
        if period > month_start(date.today()):
            raise _bad("Usage cannot be recorded for a future month")
        if period < month_start(sub.start_date):
            raise _bad("Usage cannot be recorded for a month before the plan started")
        amount = money(body.amount)
        if amount is None or not amount.is_finite() or amount < 0:
            raise _bad("Usage amount cannot be negative")
        if amount >= MAX_MONEY:
            raise _bad("Usage amount is too large")
        currency = body.currency or sub.currency
        if currency != sub.currency:
            raise _bad(f"Usage must be recorded in the plan's currency ({sub.currency})")
        reject_secret_like({"Note": body.note})

        row = (
            db.query(SoftwareUsageEntry)
            .filter(SoftwareUsageEntry.subscription_id == sub.id, SoftwareUsageEntry.period == period)
            .first()
        )
        if row is None:
            row = SoftwareUsageEntry(
                subscription_id=sub.id,
                period=period,
                amount=amount,
                currency=sub.currency,
                note=body.note,
                recorded_by=performed_by,
                actor_email=current_actor_email(),
            )
            db.add(row)
            operation, previous = "RECORDED", None
        elif row.amount == amount and (row.note or None) == body.note:
            return usage_out(row)  # nothing changed, so there is nothing to record
        else:
            operation, previous = "CORRECTED", row.amount
            row.amount = amount
            row.note = body.note
            row.recorded_by = performed_by
            row.actor_email = current_actor_email()
        db.flush()
        if period == month_start(date.today()):
            # The plan's "current period spend" is this month's usage; keep the two in step.
            sub.current_period_spend = amount
        _history(db, sub, operation=operation, period=period, amount=amount, previous=previous, performed_by=performed_by)
        db.commit()
        db.refresh(row)
        return usage_out(row)
    except HTTPException:
        db.rollback()
        raise
    except IntegrityError as exc:
        db.rollback()
        raise _bad("Could not save this usage entry. Please check the values and try again.") from exc


def remove_usage(db: Session, subscription_id: int, month: str, performed_by: str) -> None:
    try:
        sub = lock_subscription(db, subscription_id)
        if sub.status == "ARCHIVED" or sub.product.status == "ARCHIVED":
            raise _bad("Usage cannot be changed on an archived plan")
        period = parse_month(month)
        row = (
            db.query(SoftwareUsageEntry)
            .filter(SoftwareUsageEntry.subscription_id == sub.id, SoftwareUsageEntry.period == period)
            .first()
        )
        if row is None:
            raise HTTPException(status_code=404, detail="No usage is recorded for that month")
        previous = row.amount
        db.delete(row)
        if period == month_start(date.today()):
            sub.current_period_spend = None
        _history(db, sub, operation="REMOVED", period=period, amount=None, previous=previous, performed_by=performed_by)
        db.commit()
    except HTTPException:
        db.rollback()
        raise
