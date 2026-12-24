"""Software products, subscriptions, renewals, summaries, analytics, and documents.

Software is its own domain. Nothing here writes to assets, asset_assignments,
asset_history, or assets.health_status.

Product creation does not append a history row: a product that has no
subscriptions and no history can still be hard-deleted, and software_history is
immutable, so any row would make a delete impossible forever.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any

from fastapi import HTTPException, UploadFile
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload, selectinload, undefer

from app.core.actor import current_actor_email
from app.core.config import get_settings
from app.models.employee import Employee
from app.models.software import (
    ATTACHMENT_KINDS,
    SoftwareAllocation,
    SoftwareAttachment,
    SoftwareCostChange,
    SoftwareHistory,
    SoftwareProduct,
    SoftwareRenewalTerm,
    SoftwareSubscription,
    SoftwareUsageEntry,
)
from app.models.vendor import Vendor
from app.schemas.software import (
    AllocationOut,
    AttachmentOut,
    BreakdownRow,
    CostChangeOut,
    CurrencyAnalytics,
    CurrencyTotals,
    HistoryOut,
    ProductCreate,
    ProductDetail,
    ProductListOut,
    ProductOut,
    ProductUpdate,
    RenewalExposure,
    RenewalRow,
    RenewalTermOut,
    RenewRequest,
    SeriesPoint,
    SoftwareAnalytics,
    SoftwareSummary,
    SubscriptionCreate,
    SubscriptionDetail,
    SubscriptionOut,
    SubscriptionUpdate,
)
from app.services.attachments import (
    _content_type_for,
    _matches_content,
    sanitize_filename,
)
from app.services.software_allocations import (
    lock_subscription,
    open_allocation_quantity,
)
from app.services.software_costs import (
    ZERO,
    accumulate_currency_totals,
    derived_costs,
    money,
    monthly_recurring,
    normalize_commercial_fields,
)
from app.services.software_health import (
    RENEWAL_WINDOWS,
    StatusView,
    compute_status,
    in_renewal_window,
)
from app.services.software_history import append_software_history
from app.services.software_text import reject_secret_like

# Effective statuses that no longer count toward recurring or one-time totals.
UNCOUNTED_EFFECTIVE = frozenset({"ARCHIVED", "CANCELLED", "EXPIRED"})
MAX_MONEY = Decimal("10000000000")
UNUSED_SEAT_WARNING_RATIO = Decimal("0.5")

SUBSCRIPTION_FIELDS = (
    "id",
    "product_id",
    "plan_name",
    "license_model",
    "billing_cycle",
    "custom_cycle_months",
    "currency",
    "unit_price",
    "period_cost",
    "seat_count",
    "current_period_spend",
    "budget_amount",
    "start_date",
    "renewal_date",
    "trial_end_date",
    "cancellation_effective_date",
    "auto_renew",
    "status",
    "contract_reference",
    "purchase_order_reference",
    "notes",
    "cost_owner_department",
    "onboarded_on",
    "created_at",
    "updated_at",
)
COMMERCIAL_KEYS = (
    "license_model",
    "billing_cycle",
    "custom_cycle_months",
    "seat_count",
    "unit_price",
    "period_cost",
    "current_period_spend",
    "budget_amount",
    "currency",
)
# A change to any of these is a cost change and writes a software_cost_changes row.
COST_KEYS = (
    "unit_price",
    "period_cost",
    "seat_count",
    "currency",
    "billing_cycle",
    "custom_cycle_months",
)
TEXT_KEYS = ("notes", "contract_reference", "purchase_order_reference")
NOT_NULLABLE = (
    "plan_name",
    "license_model",
    "billing_cycle",
    "currency",
    "start_date",
    "auto_renew",
    "status",
)


# ------------------------------------------------------------------------- helpers


def _json(value: Any) -> Any:
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return f"{value:.2f}"
    return value


def _bad(message: str) -> HTTPException:
    return HTTPException(status_code=400, detail=message)


def _get_product(db: Session, product_id: int, *, lock: bool = False) -> SoftwareProduct:
    query = db.query(SoftwareProduct).filter(SoftwareProduct.id == product_id)
    if lock:
        query = query.with_for_update()
    product = query.first()
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
    return product


def _active_vendor(db: Session, vendor_id: int | None) -> None:
    if vendor_id is None:
        return
    vendor = db.query(Vendor).filter(Vendor.id == vendor_id).first()
    if not vendor:
        raise HTTPException(status_code=404, detail="Vendor not found")
    if (vendor.status or "").strip().lower() != "active":
        raise _bad("Vendor must be Active to be selected")


def _active_owner(db: Session, employee_id: int | None) -> None:
    if employee_id is None:
        return
    employee = db.query(Employee).filter(Employee.id == employee_id).first()
    if not employee:
        raise HTTPException(status_code=404, detail="Owner employee not found")
    if employee.status != "Active":
        raise _bad("Owner must be an Active employee")


def _check_money_range(values: dict[str, Any]) -> None:
    for key in ("unit_price", "period_cost", "current_period_spend", "budget_amount"):
        amount = values.get(key)
        if amount is not None and amount >= MAX_MONEY:
            raise _bad(f"{key} is too large")


def _validate_dates(
    start: date,
    renewal: date | None,
    trial_end: date | None,
    cancellation: date | None,
) -> None:
    if renewal is not None and renewal < start:
        raise _bad("Renewal date cannot be before the start date")
    if trial_end is not None and trial_end < start:
        raise _bad("Trial end date cannot be before the start date")
    if cancellation is not None and cancellation < start:
        raise _bad("Cancellation date cannot be before the start date")


def _reject_duplicate_subscription(
    db: Session,
    product_id: int,
    plan_name: str,
    start_date: date,
    *,
    exclude_id: int | None = None,
) -> None:
    query = db.query(SoftwareSubscription.id).filter(
        SoftwareSubscription.product_id == product_id,
        func.lower(SoftwareSubscription.plan_name) == plan_name.strip().lower(),
        SoftwareSubscription.start_date == start_date,
        SoftwareSubscription.status != "ARCHIVED",
    )
    if exclude_id is not None:
        query = query.filter(SoftwareSubscription.id != exclude_id)
    if query.first():
        raise _bad(
            "This product already has a subscription with the same plan name and start date"
        )


def _merge_commercial(sub: SoftwareSubscription, data: dict[str, Any]) -> dict[str, Any]:
    """Current values overlaid with what the client sent.

    A price field the client did not send is re-derived instead of being kept, so a
    seat change recomputes the period cost and a period-cost change recomputes the
    unit price. Fields sent together must agree (the double-counting guard).
    """
    values = {key: data.get(key, getattr(sub, key)) for key in COMMERCIAL_KEYS}
    unit_sent = "unit_price" in data
    period_sent = "period_cost" in data
    seats_sent = "seat_count" in data

    if seats_sent and values["seat_count"] is None and not unit_sent:
        values["unit_price"] = None
    if period_sent and not unit_sent:
        values["unit_price"] = None
    elif (unit_sent or seats_sent) and not period_sent and values["unit_price"] is not None:
        values["period_cost"] = None
    cycle = data.get("billing_cycle")
    if cycle is not None and cycle != "CUSTOM" and "custom_cycle_months" not in data:
        values["custom_cycle_months"] = None
    return values


def _normalize(values: dict[str, Any]) -> dict[str, Any]:
    normalized = normalize_commercial_fields(**values)
    _check_money_range(normalized)
    return normalized


# ----------------------------------------------------------------------- read models


def _open_quantity_map(db: Session, subscription_ids: list[int] | None = None) -> dict[int, int]:
    query = db.query(
        SoftwareAllocation.subscription_id,
        func.coalesce(func.sum(SoftwareAllocation.quantity), 0),
    ).filter(SoftwareAllocation.revoked_at.is_(None))
    if subscription_ids is not None:
        if not subscription_ids:
            return {}
        query = query.filter(SoftwareAllocation.subscription_id.in_(subscription_ids))
    return {sid: int(total) for sid, total in query.group_by(SoftwareAllocation.subscription_id)}


def subscription_status(sub: SoftwareSubscription, today: date | None = None) -> StatusView:
    return compute_status(
        stored_status=sub.status,
        license_model=sub.license_model,
        billing_cycle=sub.billing_cycle,
        renewal_date=sub.renewal_date,
        trial_end_date=sub.trial_end_date,
        cancellation_effective_date=sub.cancellation_effective_date,
        auto_renew=bool(sub.auto_renew),
        period_cost=sub.period_cost,
        today=today,
    )


def subscription_out(
    sub: SoftwareSubscription,
    open_quantity: int = 0,
    today: date | None = None,
) -> SubscriptionOut:
    today = today or date.today()
    view = subscription_status(sub, today)
    derived = derived_costs(
        license_model=sub.license_model,
        billing_cycle=sub.billing_cycle,
        custom_cycle_months=sub.custom_cycle_months,
        unit_price=sub.unit_price,
        period_cost=sub.period_cost,
        seat_count=sub.seat_count,
        current_period_spend=sub.current_period_spend,
        budget_amount=sub.budget_amount,
        open_allocated_quantity=open_quantity,
    )
    level = view.health_level
    reasons = list(view.health_reasons)
    if view.effective_status not in {"ARCHIVED", "CANCELLED"}:
        unused = derived["unused_seats"]
        cost = derived["unused_monthly_cost"]
        if (
            sub.seat_count
            and unused
            and cost is not None
            and cost > ZERO
            and Decimal(unused) / Decimal(sub.seat_count) >= UNUSED_SEAT_WARNING_RATIO
        ):
            reasons.append("Unused seats")
            level = level or "warning"
    data = {name: getattr(sub, name) for name in SUBSCRIPTION_FIELDS}
    return SubscriptionOut(
        **data,
        stored_status=view.stored_status,
        effective_status=view.effective_status,
        renewal_state=view.renewal_state,
        days_until_renewal=view.days_until_renewal,
        health_level=level,
        health_reasons=reasons,
        open_allocated_quantity=open_quantity,
        **derived,
    )


def allocation_out(row: SoftwareAllocation) -> AllocationOut:
    subscription = row.subscription
    product = subscription.product if subscription is not None else None
    return AllocationOut(
        id=row.id,
        subscription_id=row.subscription_id,
        product_id=product.id if product else None,
        product_name=product.name if product else None,
        plan_name=subscription.plan_name if subscription else None,
        target_type=row.target_type,
        employee_id=row.employee_id,
        employee_name=row.employee.name if row.employee else None,
        department=row.department,
        label=row.label,
        quantity=row.quantity,
        allocated_at=row.allocated_at,
        revoked_at=row.revoked_at,
        notes=row.notes,
        is_open=row.revoked_at is None,
    )


def _product_fields(product: SoftwareProduct) -> dict[str, Any]:
    return {
        "id": product.id,
        "name": product.name,
        "version": product.version,
        "vendor_id": product.vendor_id,
        "vendor_name": product.vendor.name if product.vendor else None,
        "category": product.category,
        "software_type": product.software_type,
        "description": product.description,
        "website": product.website,
        "product_url": product.product_url,
        "status": product.status,
        "owner_employee_id": product.owner_employee_id,
        "owner_name": product.owner.name if product.owner else None,
        "department": product.department,
        "notes": product.notes,
        "created_at": product.created_at,
        "updated_at": product.updated_at,
    }


def product_out(product: SoftwareProduct) -> ProductOut:
    return ProductOut(**_product_fields(product))


def _counted(product: SoftwareProduct, out: SubscriptionOut) -> bool:
    return product.status != "ARCHIVED" and out.effective_status not in UNCOUNTED_EFFECTIVE


def list_allocations(
    db: Session,
    *,
    employee_id: int | None = None,
    subscription_id: int | None = None,
    include_revoked: bool = False,
) -> list[AllocationOut]:
    query = db.query(SoftwareAllocation).options(
        joinedload(SoftwareAllocation.employee),
        joinedload(SoftwareAllocation.subscription).joinedload(SoftwareSubscription.product),
    )
    if employee_id is not None:
        query = query.filter(SoftwareAllocation.employee_id == employee_id)
    if subscription_id is not None:
        query = query.filter(SoftwareAllocation.subscription_id == subscription_id)
    if not include_revoked:
        query = query.filter(SoftwareAllocation.revoked_at.is_(None))
    rows = query.order_by(SoftwareAllocation.allocated_at.desc(), SoftwareAllocation.id.desc()).all()
    return [allocation_out(row) for row in rows]


# ---------------------------------------------------------------------------- products


def list_products(
    db: Session,
    *,
    q: str | None = None,
    category: str | None = None,
    vendor_id: int | None = None,
    status: str | None = None,
    billing_cycle: str | None = None,
    license_model: str | None = None,
    department: str | None = None,
    renewal_within_days: int | None = None,
    assigned: bool | None = None,
    cost_min: Decimal | None = None,
    cost_max: Decimal | None = None,
    currency: str | None = None,
    sort: str = "name",
    descending: bool = False,
) -> list[ProductListOut]:
    currency = currency.strip().upper() if currency else None
    if (cost_min is not None or cost_max is not None or sort == "cost") and not currency:
        raise _bad("currency is required when filtering or sorting by cost")

    products = (
        db.query(SoftwareProduct)
        .options(
            joinedload(SoftwareProduct.vendor),
            joinedload(SoftwareProduct.owner),
            selectinload(SoftwareProduct.subscriptions),
        )
        .all()
    )
    sub_ids = [sub.id for product in products for sub in product.subscriptions]
    open_map = _open_quantity_map(db, sub_ids)
    today = date.today()

    assigned_names: dict[int, set[str]] = defaultdict(set)
    if q:
        rows = (
            db.query(SoftwareSubscription.product_id, Employee.name)
            .join(SoftwareAllocation, SoftwareAllocation.subscription_id == SoftwareSubscription.id)
            .join(Employee, Employee.id == SoftwareAllocation.employee_id)
            .filter(SoftwareAllocation.revoked_at.is_(None))
            .all()
        )
        for product_id, name in rows:
            assigned_names[product_id].add((name or "").lower())

    needle = q.strip().lower() if q else None
    results: list[ProductListOut] = []
    for product in products:
        outs = [
            subscription_out(sub, open_map.get(sub.id, 0), today)
            for sub in sorted(product.subscriptions, key=lambda s: (s.start_date, s.id))
        ]
        if category and (product.category or "").lower() != category.strip().lower():
            continue
        if vendor_id is not None and product.vendor_id != vendor_id:
            continue
        if department and (product.department or "").lower() != department.strip().lower():
            continue
        if status:
            wanted = status.strip().upper()
            if product.status != wanted and not any(o.effective_status == wanted for o in outs):
                continue
        if billing_cycle and not any(o.billing_cycle == billing_cycle.strip().upper() for o in outs):
            continue
        if license_model and not any(o.license_model == license_model.strip().upper() for o in outs):
            continue
        open_total = sum(o.open_allocated_quantity for o in outs)
        if assigned is True and open_total <= 0:
            continue
        if assigned is False and open_total > 0:
            continue
        if renewal_within_days is not None and not any(
            in_renewal_window(
                renewal_date=o.renewal_date,
                within_days=renewal_within_days,
                today=today,
                auto_renew=o.auto_renew,
                stored_status=o.status,
                license_model=o.license_model,
                billing_cycle=o.billing_cycle,
                trial_end_date=o.trial_end_date,
                cancellation_effective_date=o.cancellation_effective_date,
            )
            for o in outs
        ):
            continue

        monthly: dict[str, Decimal] = {}
        for out in outs:
            if _counted(product, out) and out.monthly_recurring is not None:
                monthly[out.currency] = (monthly.get(out.currency, ZERO) + out.monthly_recurring)
        if currency and (cost_min is not None or cost_max is not None):
            amount = monthly.get(currency)
            if amount is None:
                continue
            if cost_min is not None and amount < cost_min:
                continue
            if cost_max is not None and amount > cost_max:
                continue

        if needle:
            haystack = [
                product.name,
                product.vendor.name if product.vendor else "",
                product.owner.name if product.owner else "",
                product.category or "",
                *(o.plan_name for o in outs),
                *assigned_names.get(product.id, ()),
            ]
            if not any(needle in (text or "").lower() for text in haystack):
                continue

        finite = [o for o in outs if o.seat_count is not None and _counted(product, o)]
        purchased = sum(o.seat_count for o in finite) if finite else None
        utilization = None
        if purchased:
            used = sum(o.open_allocated_quantity for o in finite)
            utilization = money(Decimal(used) * 100 / Decimal(purchased))
        upcoming = [
            o.renewal_date
            for o in outs
            if _counted(product, o) and o.renewal_date is not None and o.renewal_state in {"DUE", "UPCOMING"}
        ]
        severity = {"OVERDUE": 5, "AWAITING_CONFIRMATION": 4, "MISSING": 3, "DUE": 2, "UPCOMING": 1}
        states = [o.renewal_state for o in outs if _counted(product, o) and o.renewal_state in severity]
        results.append(
            ProductListOut(
                **_product_fields(product),
                subscription_count=len(outs),
                open_allocated_quantity=open_total,
                purchased_seats=purchased,
                utilization_percent=utilization,
                next_renewal_date=min(upcoming) if upcoming else None,
                worst_renewal_state=max(states, key=lambda s: severity[s]) if states else None,
                monthly_recurring_by_currency={k: money(v) or ZERO for k, v in monthly.items()},
                subscriptions=outs,
            )
        )

    def key(row: ProductListOut):
        if sort == "cost":
            amount = row.monthly_recurring_by_currency.get(currency)
            return (amount is None, amount or ZERO)
        if sort == "renewal_date":
            return (row.next_renewal_date is None, row.next_renewal_date or date.max)
        if sort == "utilization":
            return (row.utilization_percent is None, row.utilization_percent or ZERO)
        if sort == "vendor":
            return ((row.vendor_name or "").lower() == "", (row.vendor_name or "").lower(), row.name.lower())
        return (row.name.lower(), row.id)

    results.sort(key=key, reverse=descending)
    return results


def get_product_detail(db: Session, product_id: int) -> ProductDetail:
    product = (
        db.query(SoftwareProduct)
        .options(
            joinedload(SoftwareProduct.vendor),
            joinedload(SoftwareProduct.owner),
            selectinload(SoftwareProduct.subscriptions).selectinload(SoftwareSubscription.cost_changes),
            selectinload(SoftwareProduct.subscriptions).selectinload(SoftwareSubscription.renewal_terms),
            selectinload(SoftwareProduct.attachments),
        )
        .filter(SoftwareProduct.id == product_id)
        .first()
    )
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
    subs = sorted(product.subscriptions, key=lambda s: (s.start_date, s.id), reverse=True)
    open_map = _open_quantity_map(db, [s.id for s in subs])
    allocation_rows = (
        db.query(SoftwareAllocation)
        .options(
            joinedload(SoftwareAllocation.employee),
            joinedload(SoftwareAllocation.subscription).joinedload(SoftwareSubscription.product),
        )
        .filter(SoftwareAllocation.subscription_id.in_([s.id for s in subs] or [0]))
        .order_by(SoftwareAllocation.allocated_at.desc(), SoftwareAllocation.id.desc())
        .all()
    )
    by_sub: dict[int, list[AllocationOut]] = defaultdict(list)
    for row in allocation_rows:
        by_sub[row.subscription_id].append(allocation_out(row))
    for rows in by_sub.values():
        rows.sort(key=lambda a: (not a.is_open,))  # open first, stable within each group

    today = date.today()
    details: list[SubscriptionDetail] = []
    worst: tuple[int, str, list[str]] = (0, "", [])
    for sub in subs:
        out = subscription_out(sub, open_map.get(sub.id, 0), today)
        details.append(
            SubscriptionDetail(
                **out.model_dump(),
                product_name=product.name,
                allocations=by_sub.get(sub.id, []),
                renewal_terms=[
                    RenewalTermOut.model_validate(t)
                    for t in sorted(sub.renewal_terms, key=lambda t: t.id, reverse=True)
                ],
                cost_changes=[
                    CostChangeOut.model_validate(c)
                    for c in sorted(sub.cost_changes, key=lambda c: c.id, reverse=True)
                ],
            )
        )
        if _counted(product, out) and out.health_level:
            rank = 2 if out.health_level == "critical" else 1
            if rank > worst[0]:
                worst = (rank, out.health_level, out.health_reasons)
    history = (
        db.query(SoftwareHistory)
        .filter(SoftwareHistory.product_id == product_id)
        .order_by(SoftwareHistory.created_at.desc(), SoftwareHistory.id.desc())
        .all()
    )
    return ProductDetail(
        **_product_fields(product),
        subscriptions=details,
        history=[HistoryOut.model_validate(h) for h in history],
        attachments=[AttachmentOut.model_validate(a) for a in product.attachments],
        health_level=worst[1] or None,
        health_reasons=worst[2],
    )


def list_product_history(db: Session, product_id: int) -> list[HistoryOut]:
    _get_product(db, product_id)
    rows = (
        db.query(SoftwareHistory)
        .filter(SoftwareHistory.product_id == product_id)
        .order_by(SoftwareHistory.created_at.desc(), SoftwareHistory.id.desc())
        .all()
    )
    return [HistoryOut.model_validate(row) for row in rows]


def get_subscription_detail(db: Session, subscription_id: int) -> SubscriptionDetail:
    sub = (
        db.query(SoftwareSubscription)
        .options(
            selectinload(SoftwareSubscription.cost_changes),
            selectinload(SoftwareSubscription.renewal_terms),
            joinedload(SoftwareSubscription.product),
        )
        .filter(SoftwareSubscription.id == subscription_id)
        .first()
    )
    if not sub:
        raise HTTPException(status_code=404, detail="Subscription not found")
    out = subscription_out(sub, open_allocation_quantity(db, sub.id))
    rows = (
        db.query(SoftwareAllocation)
        .options(
            joinedload(SoftwareAllocation.employee),
            joinedload(SoftwareAllocation.subscription).joinedload(SoftwareSubscription.product),
        )
        .filter(SoftwareAllocation.subscription_id == sub.id)
        .order_by(SoftwareAllocation.allocated_at.desc(), SoftwareAllocation.id.desc())
        .all()
    )
    allocations = [allocation_out(row) for row in rows]
    allocations.sort(key=lambda a: (not a.is_open,))
    return SubscriptionDetail(
        **out.model_dump(),
        product_name=sub.product.name,
        allocations=allocations,
        renewal_terms=[
            RenewalTermOut.model_validate(t)
            for t in sorted(sub.renewal_terms, key=lambda t: t.id, reverse=True)
        ],
        cost_changes=[
            CostChangeOut.model_validate(c)
            for c in sorted(sub.cost_changes, key=lambda c: c.id, reverse=True)
        ],
    )


_PRODUCT_TEXT_LABELS = {
    "name": "Name",
    "version": "Software version",
    "category": "Category",
    "software_type": "Software type",
    "description": "Description",
    "website": "Website",
    "product_url": "Product URL",
    "department": "Department",
    "notes": "Notes",
}


def create_product(db: Session, body: ProductCreate, performed_by: str) -> SoftwareProduct:
    data = body.model_dump()
    reject_secret_like({label: data.get(key) for key, label in _PRODUCT_TEXT_LABELS.items()})
    _active_vendor(db, data.get("vendor_id"))
    _active_owner(db, data.get("owner_employee_id"))
    product = SoftwareProduct(**data)
    db.add(product)
    db.commit()
    db.refresh(product)
    return product


def update_product(
    db: Session,
    product_id: int,
    body: ProductUpdate,
    performed_by: str,
) -> SoftwareProduct:
    product = _get_product(db, product_id, lock=True)
    data = body.model_dump(exclude_unset=True)
    if "name" in data and not data["name"]:
        raise _bad("Name is required")
    if data.get("status") == "ARCHIVED":
        raise _bad("Use the archive action to archive a product")
    if data.get("status") is None and "status" in data:
        raise _bad("Status cannot be empty")
    reject_secret_like(
        {label: data.get(key) for key, label in _PRODUCT_TEXT_LABELS.items() if key in data}
    )
    if "vendor_id" in data and data["vendor_id"] != product.vendor_id:
        _active_vendor(db, data["vendor_id"])
    if "owner_employee_id" in data and data["owner_employee_id"] != product.owner_employee_id:
        _active_owner(db, data["owner_employee_id"])
    changed: dict[str, Any] = {}
    text_changed: list[str] = []
    for key, value in data.items():
        old = getattr(product, key)
        if old == value:
            continue
        if key in {"description", "notes"}:
            text_changed.append(key)
        else:
            changed[key] = [_json(old), _json(value)]
        setattr(product, key, value)
    if changed or text_changed:
        metadata: dict[str, Any] = {"changed": changed}
        if text_changed:
            metadata["text_fields_changed"] = text_changed
        append_software_history(
            db,
            product_id=product.id,
            action="UPDATED",
            description=f"Updated {product.name}: " + ", ".join([*changed, *text_changed]),
            performed_by=performed_by,
            event_date=date.today(),
            metadata=metadata,
        )
    db.commit()
    db.refresh(product)
    return product


def archive_product(db: Session, product_id: int, performed_by: str) -> SoftwareProduct:
    product = _get_product(db, product_id, lock=True)
    if product.status == "ARCHIVED":
        raise _bad("Product is already archived")
    archived: list[int] = []
    for sub in (
        db.query(SoftwareSubscription)
        .filter(SoftwareSubscription.product_id == product.id, SoftwareSubscription.status != "ARCHIVED")
        .with_for_update()
        .all()
    ):
        sub.status = "ARCHIVED"
        archived.append(sub.id)
    product.status = "ARCHIVED"
    append_software_history(
        db,
        product_id=product.id,
        action="ARCHIVED",
        description=f"Archived {product.name}",
        performed_by=performed_by,
        event_date=date.today(),
        metadata={"subscription_ids": archived},
    )
    db.commit()
    db.refresh(product)
    return product


def delete_product(db: Session, product_id: int) -> None:
    """Hard delete only when the product has no subscriptions and no history."""
    product = _get_product(db, product_id, lock=True)
    if db.query(SoftwareSubscription.id).filter(SoftwareSubscription.product_id == product.id).first():
        raise _bad("This product has subscriptions. Archive it instead of deleting it.")
    if db.query(SoftwareHistory.id).filter(SoftwareHistory.product_id == product.id).first():
        raise _bad("This product has history, so the record is kept. Archive it instead.")
    db.delete(product)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise _bad("This product cannot be deleted because other records refer to it.") from exc


# ------------------------------------------------------------------------ subscriptions


def create_subscription(
    db: Session,
    product_id: int,
    body: SubscriptionCreate,
    performed_by: str,
) -> SoftwareSubscription:
    product = _get_product(db, product_id, lock=True)
    if product.status == "ARCHIVED":
        raise _bad("Cannot add a subscription to an archived product")
    data = body.model_dump()
    reject_secret_like(
        {
            "Plan name": data["plan_name"],
            "Contract reference": data["contract_reference"],
            "Purchase order reference": data["purchase_order_reference"],
            "Notes": data["notes"],
        }
    )
    commercial = _normalize({key: data[key] for key in COMMERCIAL_KEYS})
    _validate_dates(
        data["start_date"],
        data["renewal_date"],
        data["trial_end_date"],
        data["cancellation_effective_date"],
    )
    _reject_duplicate_subscription(db, product.id, data["plan_name"], data["start_date"])

    fields = {key: value for key, value in data.items() if key not in COMMERCIAL_KEYS}
    sub = SoftwareSubscription(product_id=product.id, **fields, **commercial)
    db.add(sub)
    db.flush()
    append_software_history(
        db,
        product_id=product.id,
        subscription_id=sub.id,
        action="SUBSCRIBED",
        description=f"Added subscription {sub.plan_name} to {product.name}",
        performed_by=performed_by,
        event_date=sub.start_date,
        metadata={
            "plan_name": sub.plan_name,
            "license_model": sub.license_model,
            "billing_cycle": sub.billing_cycle,
            "currency": sub.currency,
            "unit_price": _json(sub.unit_price),
            "period_cost": _json(sub.period_cost),
            "seat_count": sub.seat_count,
        },
    )
    db.commit()
    db.refresh(sub)
    return sub


def _refuse_currency_change_with_usage(db: Session, sub: SoftwareSubscription, new_currency: str | None) -> None:
    """Monthly usage is kept in the currency it was billed in and is never converted.

    So a plan keeps its currency for as long as it has usage entries; changing it would show the old
    amounts under the new currency.
    """
    if not new_currency or new_currency == sub.currency:
        return
    recorded = (
        db.query(func.count(SoftwareUsageEntry.id)).filter(SoftwareUsageEntry.subscription_id == sub.id).scalar() or 0
    )
    if recorded:
        raise _bad(
            f"Currency cannot be changed while monthly usage is recorded on this plan in {sub.currency} "
            f"({recorded} month{'' if recorded == 1 else 's'}). Remove those entries, or add a new plan in {new_currency}."
        )


def update_subscription(
    db: Session,
    subscription_id: int,
    body: SubscriptionUpdate,
    performed_by: str,
) -> SoftwareSubscription:
    try:
        sub = lock_subscription(db, subscription_id)
        data = body.model_dump(exclude_unset=True)
        for key in NOT_NULLABLE:
            if key in data and data[key] is None:
                raise _bad(f"{key} cannot be empty")
        reject_secret_like(
            {
                "Plan name": data.get("plan_name"),
                "Contract reference": data.get("contract_reference"),
                "Purchase order reference": data.get("purchase_order_reference"),
                "Notes": data.get("notes"),
            }
        )
        commercial = _normalize(_merge_commercial(sub, data))
        _refuse_currency_change_with_usage(db, sub, commercial["currency"])
        seats = commercial["seat_count"]
        if seats is not None and seats < open_allocation_quantity(db, sub.id):
            raise _bad(
                "Seat count cannot be lower than the seats already allocated. Revoke allocations first."
            )

        plain = {key: data[key] for key in data if key not in COMMERCIAL_KEYS}
        start = plain.get("start_date", sub.start_date)
        renewal = plain.get("renewal_date", sub.renewal_date)
        trial_end = plain.get("trial_end_date", sub.trial_end_date)
        cancellation = plain.get("cancellation_effective_date", sub.cancellation_effective_date)
        _validate_dates(start, renewal, trial_end, cancellation)
        if "plan_name" in plain or "start_date" in plain:
            _reject_duplicate_subscription(
                db,
                sub.product_id,
                plain.get("plan_name", sub.plan_name),
                start,
                exclude_id=sub.id,
            )

        previous = {key: getattr(sub, key) for key in (*COMMERCIAL_KEYS, *plain)}
        old_cost = {key: getattr(sub, key) for key in COST_KEYS}
        for key, value in {**plain, **commercial}.items():
            setattr(sub, key, value)

        changed = {
            key: [_json(previous[key]), _json(getattr(sub, key))]
            for key in previous
            if previous[key] != getattr(sub, key) and key not in TEXT_KEYS
        }
        text_changed = [key for key in TEXT_KEYS if key in previous and previous[key] != getattr(sub, key)]
        new_cost = {key: getattr(sub, key) for key in COST_KEYS}
        cost_changed = old_cost != new_cost

        if cost_changed:
            db.add(
                SoftwareCostChange(
                    subscription_id=sub.id,
                    source="EDIT",
                    previous_unit_price=old_cost["unit_price"],
                    new_unit_price=new_cost["unit_price"],
                    previous_period_cost=old_cost["period_cost"],
                    new_period_cost=new_cost["period_cost"],
                    previous_seat_count=old_cost["seat_count"],
                    new_seat_count=new_cost["seat_count"],
                    previous_currency=old_cost["currency"],
                    new_currency=new_cost["currency"],
                    previous_billing_cycle=old_cost["billing_cycle"],
                    new_billing_cycle=new_cost["billing_cycle"],
                    previous_custom_cycle_months=old_cost["custom_cycle_months"],
                    new_custom_cycle_months=new_cost["custom_cycle_months"],
                    actor_email=current_actor_email(),
                )
            )
            append_software_history(
                db,
                product_id=sub.product_id,
                subscription_id=sub.id,
                action="COST_CHANGED",
                description=f"Changed pricing for {sub.plan_name}",
                performed_by=performed_by,
                event_date=date.today(),
                metadata={
                    "previous": {k: _json(v) for k, v in old_cost.items()},
                    "new": {k: _json(v) for k, v in new_cost.items()},
                },
            )
        other = {k: v for k, v in changed.items() if not (cost_changed and k in COST_KEYS)}
        if other or text_changed:
            archived_now = "status" in other and sub.status == "ARCHIVED"
            metadata: dict[str, Any] = {"changed": other}
            if text_changed:
                metadata["text_fields_changed"] = text_changed
            append_software_history(
                db,
                product_id=sub.product_id,
                subscription_id=sub.id,
                action="ARCHIVED" if archived_now else "UPDATED",
                description=(
                    f"Archived subscription {sub.plan_name}"
                    if archived_now
                    else f"Updated {sub.plan_name}: " + ", ".join([*other, *text_changed])
                ),
                performed_by=performed_by,
                event_date=date.today(),
                metadata=metadata,
            )
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except IntegrityError as exc:
        db.rollback()
        raise _bad("Could not save this subscription. Please check the values and try again.") from exc
    db.refresh(sub)
    return sub


def archive_subscription(db: Session, subscription_id: int, performed_by: str) -> SoftwareSubscription:
    sub = lock_subscription(db, subscription_id)
    if sub.status == "ARCHIVED":
        raise _bad("Subscription is already archived")
    previous_status = sub.status
    sub.status = "ARCHIVED"
    append_software_history(
        db,
        product_id=sub.product_id,
        subscription_id=sub.id,
        action="ARCHIVED",
        description=f"Archived subscription {sub.plan_name}",
        performed_by=performed_by,
        event_date=date.today(),
        metadata={"changed": {"status": [previous_status, "ARCHIVED"]}},
    )
    db.commit()
    db.refresh(sub)
    return sub


RENEWABLE_STATUSES = frozenset({"ACTIVE", "TRIAL", "PENDING", "RENEWING", "EXPIRED"})


def renew_subscription(
    db: Session,
    subscription_id: int,
    body: RenewRequest,
    performed_by: str,
) -> SoftwareSubscription:
    """Record a renewal in one transaction.

    The subscription row is locked, the immutable renewal-term row (and a linked
    cost-change row when a financial column changed) and the RENEWED history row are
    inserted, the subscription moves to the new term, and one commit ends it. Any
    failure rolls everything back, so the subscription never sits on the new term
    without its history.
    """
    try:
        sub = lock_subscription(db, subscription_id)
        if sub.status not in RENEWABLE_STATUSES:
            raise _bad(f"A {sub.status.lower()} subscription cannot be renewed")
        if sub.billing_cycle == "ONE_TIME" or sub.license_model == "PERPETUAL":
            raise _bad(
                "One-time and perpetual purchases do not renew. Edit the subscription instead."
            )
        product = _get_product(db, sub.product_id)
        if product.status == "ARCHIVED":
            raise _bad("Cannot renew a subscription of an archived product")

        data = body.model_dump(exclude_unset=True)
        new_start = data.pop("new_start_date")
        new_renewal = data.pop("new_renewal_date")
        new_plan = data.pop("plan_name", None) or sub.plan_name
        new_auto = data.pop("auto_renew", None)
        new_auto = bool(sub.auto_renew) if new_auto is None else new_auto
        new_contract = data.pop("contract_reference", sub.contract_reference)
        new_po = data.pop("purchase_order_reference", sub.purchase_order_reference)
        reject_secret_like(
            {
                "Plan name": new_plan,
                "Contract reference": new_contract,
                "Purchase order reference": new_po,
            }
        )
        if new_renewal <= new_start:
            raise _bad("New renewal date must be after the new start date")
        if new_start < sub.start_date:
            raise _bad("New start date cannot be before the previous start date")
        for key in ("billing_cycle",):
            if key in data and data[key] is None:
                raise _bad(f"{key} cannot be empty")

        commercial = _normalize(_merge_commercial(sub, data))
        if commercial["billing_cycle"] == "ONE_TIME":
            raise _bad("A renewal cannot change the plan to a one-time purchase. Edit the subscription instead.")
        seats = commercial["seat_count"]
        if seats is not None and seats < open_allocation_quantity(db, sub.id):
            raise _bad(
                "Seat count cannot be lower than the seats already allocated. Revoke allocations first."
            )
        _reject_duplicate_subscription(db, sub.product_id, new_plan, new_start, exclude_id=sub.id)

        old = {key: getattr(sub, key) for key in COST_KEYS}
        previous_plan = sub.plan_name
        previous_start = sub.start_date
        previous_renewal = sub.renewal_date
        previous_status = sub.status

        term = SoftwareRenewalTerm(
            subscription_id=sub.id,
            renewed_at=datetime.now(timezone.utc),
            actor_email=current_actor_email(),
            performed_by=performed_by,
            previous_plan_name=previous_plan,
            new_plan_name=new_plan,
            previous_start_date=previous_start,
            new_start_date=new_start,
            previous_renewal_date=previous_renewal,
            new_renewal_date=new_renewal,
            previous_billing_cycle=old["billing_cycle"],
            new_billing_cycle=commercial["billing_cycle"],
            previous_custom_cycle_months=old["custom_cycle_months"],
            new_custom_cycle_months=commercial["custom_cycle_months"],
            license_model=sub.license_model,
            currency=sub.currency,
            previous_unit_price=old["unit_price"],
            new_unit_price=commercial["unit_price"],
            previous_period_cost=old["period_cost"],
            new_period_cost=commercial["period_cost"],
            previous_seat_count=old["seat_count"],
            new_seat_count=commercial["seat_count"],
            auto_renew=new_auto,
            contract_reference=new_contract,
            purchase_order_reference=new_po,
        )
        db.add(term)
        db.flush()

        cost_changed = any(old[key] != commercial[key] for key in COST_KEYS)
        if cost_changed:
            db.add(
                SoftwareCostChange(
                    subscription_id=sub.id,
                    source="RENEWAL",
                    renewal_term_id=term.id,
                    previous_unit_price=old["unit_price"],
                    new_unit_price=commercial["unit_price"],
                    previous_period_cost=old["period_cost"],
                    new_period_cost=commercial["period_cost"],
                    previous_seat_count=old["seat_count"],
                    new_seat_count=commercial["seat_count"],
                    previous_currency=old["currency"],
                    new_currency=commercial["currency"],
                    previous_billing_cycle=old["billing_cycle"],
                    new_billing_cycle=commercial["billing_cycle"],
                    previous_custom_cycle_months=old["custom_cycle_months"],
                    new_custom_cycle_months=commercial["custom_cycle_months"],
                    actor_email=current_actor_email(),
                )
            )
        append_software_history(
            db,
            product_id=sub.product_id,
            subscription_id=sub.id,
            action="RENEWED",
            description=(
                f"Renewed {new_plan}: {new_start.isoformat()} to {new_renewal.isoformat()}"
            ),
            performed_by=performed_by,
            event_date=new_start,
            metadata={
                "renewal_term_id": term.id,
                "previous_start_date": _json(previous_start),
                "previous_renewal_date": _json(previous_renewal),
                "new_start_date": _json(new_start),
                "new_renewal_date": _json(new_renewal),
                "previous_status": previous_status,
                "cost_changed": cost_changed,
            },
        )

        for key, value in commercial.items():
            setattr(sub, key, value)
        sub.plan_name = new_plan
        sub.start_date = new_start
        sub.renewal_date = new_renewal
        sub.auto_renew = new_auto
        sub.contract_reference = new_contract
        sub.purchase_order_reference = new_po
        # Converting a trial or recovering an expired term is exactly this explicit action.
        sub.status = "ACTIVE"
        sub.trial_end_date = None
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise _bad("Could not record this renewal. Please check the values and try again.") from exc
    except Exception:
        db.rollback()
        raise
    db.refresh(sub)
    return sub


# ---------------------------------------------------------------------- summary/lists


def _all_subscriptions(db: Session) -> list[tuple[SoftwareProduct, SoftwareSubscription]]:
    rows = (
        db.query(SoftwareProduct, SoftwareSubscription)
        .join(SoftwareSubscription, SoftwareSubscription.product_id == SoftwareProduct.id)
        .options(joinedload(SoftwareProduct.vendor))
        .order_by(SoftwareProduct.name, SoftwareSubscription.id)
        .all()
    )
    return [(product, sub) for product, sub in rows]


def get_summary(db: Session) -> SoftwareSummary:
    today = date.today()
    pairs = _all_subscriptions(db)
    open_map = _open_quantity_map(db)
    by_currency: dict[str, dict[str, Any]] = {}
    flags: dict[str, set[str]] = defaultdict(set)
    by_status: dict[str, int] = defaultdict(int)
    by_state: dict[str, int] = defaultdict(int)
    due_30 = awaiting = overdue = critical = warning = 0

    for product, sub in pairs:
        out = subscription_out(sub, open_map.get(sub.id, 0), today)
        by_status[out.effective_status] += 1
        # Expired subscriptions still need attention, so renewal and health counts
        # include them; money totals below do not.
        if product.status == "ARCHIVED" or out.effective_status in {"ARCHIVED", "CANCELLED"}:
            continue
        by_state[out.renewal_state] += 1
        if out.renewal_state == "AWAITING_CONFIRMATION":
            awaiting += 1
        if out.renewal_state == "OVERDUE":
            overdue += 1
        days = out.days_until_renewal
        if out.renewal_state in {"DUE", "UPCOMING"} and days is not None and 0 <= days <= 30:
            due_30 += 1
        if out.health_level == "critical":
            critical += 1
        elif out.health_level == "warning":
            warning += 1
        if not _counted(product, out):
            continue
        accumulate_currency_totals(
            by_currency,
            currency=out.currency,
            derived=out.model_dump(),
            budget_amount=out.budget_amount,
        )
        if out.spend_basis in {"ACTUAL", "BUDGET"}:
            flags[out.currency].add(out.spend_basis)

    products = db.query(SoftwareProduct.status).all()
    totals: list[CurrencyTotals] = []
    for code in sorted(by_currency):
        bucket = by_currency[code]
        basis = flags.get(code, set())
        spend_basis = "MIXED" if len(basis) == 2 else (next(iter(basis)) if basis else "NONE")
        totals.append(CurrencyTotals(currency=code, spend_basis=spend_basis, **bucket))
    return SoftwareSummary(
        product_count=len(products),
        active_product_count=sum(1 for (state,) in products if state == "ACTIVE"),
        subscription_count=len(pairs),
        open_allocation_count=db.query(func.count(SoftwareAllocation.id))
        .filter(SoftwareAllocation.revoked_at.is_(None))
        .scalar()
        or 0,
        by_effective_status=dict(by_status),
        by_renewal_state=dict(by_state),
        renewals_due_30_days=due_30,
        awaiting_confirmation_count=awaiting,
        overdue_count=overdue,
        critical_count=critical,
        warning_count=warning,
        by_currency=totals,
    )


def list_renewals(db: Session, within_days: int = 30) -> list[RenewalRow]:
    today = date.today()
    rows: list[RenewalRow] = []
    for product, sub in _all_subscriptions(db):
        if product.status == "ARCHIVED":
            continue
        if not in_renewal_window(
            renewal_date=sub.renewal_date,
            within_days=within_days,
            today=today,
            auto_renew=bool(sub.auto_renew),
            stored_status=sub.status,
            license_model=sub.license_model,
            billing_cycle=sub.billing_cycle,
            trial_end_date=sub.trial_end_date,
            cancellation_effective_date=sub.cancellation_effective_date,
        ):
            continue
        view = subscription_status(sub, today)
        rows.append(
            RenewalRow(
                subscription_id=sub.id,
                product_id=product.id,
                product_name=product.name,
                vendor_name=product.vendor.name if product.vendor else None,
                plan_name=sub.plan_name,
                currency=sub.currency,
                period_cost=sub.period_cost,
                renewal_date=sub.renewal_date,
                days_until_renewal=view.days_until_renewal,
                auto_renew=bool(sub.auto_renew),
                stored_status=view.stored_status,
                effective_status=view.effective_status,
                renewal_state=view.renewal_state,
            )
        )
    rows.sort(key=lambda r: (r.renewal_date or date.max, r.subscription_id))
    return rows


def _month_ends(today: date, months: int = 12) -> list[date]:
    """Last day of each of the last `months` months; the current month ends today."""
    ends: list[date] = [today]
    first_of_month = today.replace(day=1)
    for _ in range(months - 1):
        last_day_before = first_of_month.fromordinal(first_of_month.toordinal() - 1)
        ends.append(last_day_before)
        first_of_month = last_day_before.replace(day=1)
    return list(reversed(ends))


def _state_at(sub: SoftwareSubscription, changes: list[SoftwareCostChange], when: date) -> dict[str, Any]:
    if not changes:
        return {key: getattr(sub, key) for key in COST_KEYS}
    last = None
    for change in changes:
        if change.created_at.date() <= when:
            last = change
        else:
            break
    prefix = "new_" if last is not None else "previous_"
    source = last if last is not None else changes[0]
    return {
        "unit_price": getattr(source, f"{prefix}unit_price"),
        "period_cost": getattr(source, f"{prefix}period_cost"),
        "seat_count": getattr(source, f"{prefix}seat_count"),
        "currency": getattr(source, f"{prefix}currency") or sub.currency,
        "billing_cycle": getattr(source, f"{prefix}billing_cycle") or sub.billing_cycle,
        "custom_cycle_months": getattr(source, f"{prefix}custom_cycle_months"),
    }


def get_analytics(db: Session) -> SoftwareAnalytics:
    today = date.today()
    open_map = _open_quantity_map(db)
    pairs = (
        db.query(SoftwareProduct, SoftwareSubscription)
        .join(SoftwareSubscription, SoftwareSubscription.product_id == SoftwareProduct.id)
        .options(
            joinedload(SoftwareProduct.vendor),
            selectinload(SoftwareSubscription.cost_changes),
        )
        .all()
    )
    vendor_rows: dict[tuple[str, str], dict[str, Any]] = {}
    category_rows: dict[tuple[str, str], dict[str, Any]] = {}
    labels: dict[tuple[str, str, str], str] = {}
    exposure: dict[str, dict[int, list]] = defaultdict(
        lambda: {window: [0, ZERO] for window in RENEWAL_WINDOWS}
    )
    series_pairs: list[tuple[SoftwareSubscription, list[SoftwareCostChange]]] = []

    for product, sub in pairs:
        out = subscription_out(sub, open_map.get(sub.id, 0), today)
        if not _counted(product, out):
            continue
        derived = out.model_dump()
        vendor_key = str(product.vendor_id) if product.vendor_id else "none"
        labels[("vendor", out.currency, vendor_key)] = (
            product.vendor.name if product.vendor else "No vendor"
        )
        accumulate_currency_totals(
            vendor_rows.setdefault((out.currency, vendor_key), {}),
            currency=out.currency,
            derived=derived,
            budget_amount=out.budget_amount,
        )
        category_key = product.category or "Uncategorized"
        labels[("category", out.currency, category_key)] = category_key
        accumulate_currency_totals(
            category_rows.setdefault((out.currency, category_key), {}),
            currency=out.currency,
            derived=derived,
            budget_amount=out.budget_amount,
        )
        days = out.days_until_renewal
        recurring = out.one_time_expenditure is None
        if recurring and out.renewal_state in {"DUE", "UPCOMING"} and days is not None and days >= 0:
            for window in RENEWAL_WINDOWS:
                if days <= window:
                    entry = exposure[out.currency][window]
                    entry[0] += 1
                    if out.period_cost is not None:
                        entry[1] = money(entry[1] + out.period_cost) or ZERO
        series_pairs.append((sub, sorted(sub.cost_changes, key=lambda c: (c.created_at, c.id))))

    def rows_for(source: dict, kind: str, code: str) -> list[BreakdownRow]:
        rows = []
        for (currency, key), holder in source.items():
            if currency != code:
                continue
            bucket = holder[code]
            rows.append(
                BreakdownRow(
                    key=key,
                    label=labels[(kind, code, key)],
                    subscription_count=bucket["subscription_count"],
                    monthly_recurring=bucket["monthly_recurring"],
                    annualized_recurring=bucket["annualized_recurring"],
                    one_time=bucket["one_time"],
                    actual_usage=bucket["actual_usage"],
                    budget=bucket["budget"],
                )
            )
        rows.sort(key=lambda r: (-r.monthly_recurring, r.label.lower()))
        return rows

    currencies = sorted({code for code, _ in vendor_rows} | {code for code, _ in category_rows})
    by_currency = [
        CurrencyAnalytics(
            currency=code,
            by_vendor=rows_for(vendor_rows, "vendor", code),
            by_category=rows_for(category_rows, "category", code),
            renewal_exposure=[
                RenewalExposure(
                    window_days=window,
                    subscription_count=exposure[code][window][0],
                    committed_period_cost=exposure[code][window][1],
                )
                for window in sorted(RENEWAL_WINDOWS)
            ],
        )
        for code in currencies
    ]

    series: list[SeriesPoint] = []
    for when in _month_ends(today):
        totals: dict[str, Decimal] = {}
        for sub, changes in series_pairs:
            if sub.created_at is not None and sub.created_at.date() > when:
                continue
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
        series.append(SeriesPoint(month=when.strftime("%Y-%m"), monthly_recurring=totals))
    return SoftwareAnalytics(by_currency=by_currency, monthly_series=series)


# -------------------------------------------------------------------------- documents


def save_software_attachment(
    db: Session,
    product_id: int,
    upload: UploadFile,
    kind: str,
    uploaded_by: str,
) -> SoftwareAttachment:
    product = _get_product(db, product_id)
    if product.status == "ARCHIVED":
        raise _bad("Cannot attach files to an archived product")
    kind = (kind or "").strip().upper()
    if kind not in ATTACHMENT_KINDS:
        raise _bad("Attachment kind must be INVOICE, CONTRACT, PURCHASE_ORDER, or LICENSE_AGREEMENT")

    original = sanitize_filename(upload.filename or "file")
    content_type = _content_type_for(upload, original)
    data = upload.file.read()
    if not data:
        raise _bad("File is empty")
    if len(data) > get_settings().max_upload_bytes:
        raise _bad("File is larger than 10 MB")
    if not _matches_content(content_type, data):
        raise _bad("File contents do not match a PDF, JPG, PNG, or WEBP")

    row = SoftwareAttachment(
        product_id=product.id,
        kind=kind,
        original_filename=original,
        stored_filename=f"{uuid.uuid4().hex}_{original}",
        content_type=content_type,
        size_bytes=len(data),
        file_data=data,
        uploaded_by=uploaded_by,
    )
    db.add(row)
    db.flush()
    append_software_history(
        db,
        product_id=product.id,
        action="ATTACHMENT_ADDED",
        description=f"Added {kind.replace('_', ' ').lower()} document {original}",
        performed_by=uploaded_by,
        event_date=date.today(),
        metadata={"attachment_id": row.id, "kind": kind},
    )
    db.commit()
    db.refresh(row)
    return row


def load_software_attachment(db: Session, product_id: int, attachment_id: int) -> SoftwareAttachment:
    """The attachment must belong to the product in the URL, else 404."""
    attachment = (
        db.query(SoftwareAttachment)
        .options(undefer(SoftwareAttachment.file_data))
        .filter(
            SoftwareAttachment.id == attachment_id,
            SoftwareAttachment.product_id == product_id,
        )
        .first()
    )
    if not attachment:
        raise HTTPException(status_code=404, detail="Attachment not found")
    if not attachment.file_data:
        raise HTTPException(status_code=404, detail="Attachment file is missing")
    return attachment


def delete_software_attachment(
    db: Session,
    product_id: int,
    attachment_id: int,
    performed_by: str,
) -> None:
    product = _get_product(db, product_id)
    attachment = (
        db.query(SoftwareAttachment)
        .filter(
            SoftwareAttachment.id == attachment_id,
            SoftwareAttachment.product_id == product_id,
        )
        .first()
    )
    if not attachment:
        raise HTTPException(status_code=404, detail="Attachment not found")
    if product.status == "ARCHIVED":
        raise _bad("Cannot remove files from an archived product")
    name, kind = attachment.original_filename, attachment.kind
    db.delete(attachment)
    append_software_history(
        db,
        product_id=product.id,
        action="ATTACHMENT_REMOVED",
        description=f"Removed {kind.replace('_', ' ').lower()} document {name}",
        performed_by=performed_by,
        event_date=date.today(),
        metadata={"attachment_id": attachment_id, "kind": kind},
    )
    db.commit()
