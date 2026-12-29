"""Allocate, reassign, and revoke software seats.

Every action locks the subscription row first (the same style as hardware
assignment), sums the open quantities under that lock, and only then writes.
The seat-cap trigger and the one-open-employee unique index are the backstop
if a caller forgets the lock; their errors become the same 400 the hardware
assign path returns.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError, InternalError
from sqlalchemy.orm import Session

from app.models.employee import Employee
from app.models.software import (
    SoftwareAllocation,
    SoftwareProduct,
    SoftwareSubscription,
)
from app.schemas.software import AllocationCreate, AllocationReassign, AllocationRevoke
from app.services.employees import canonical_value
from app.services.software_history import append_software_history
from app.services.software_text import reject_secret_like

# New allocations are not accepted on these stored statuses. Revoking is always allowed.
BLOCKED_FOR_NEW_ALLOCATION = frozenset({"ARCHIVED", "CANCELLED"})

CONFLICT_DETAIL = "Could not save this allocation. Please try again."


@dataclass(frozen=True)
class _Target:
    target_type: str
    employee_id: int | None
    department: str | None
    label: str | None
    quantity: int
    notes: str | None
    employee: Employee | None = None


def lock_subscription(db: Session, subscription_id: int) -> SoftwareSubscription:
    """Load the subscription and lock its row until this action commits."""
    subscription = (
        db.query(SoftwareSubscription)
        .filter(SoftwareSubscription.id == subscription_id)
        .with_for_update()
        .first()
    )
    if not subscription:
        raise HTTPException(status_code=404, detail="Subscription not found")
    return subscription


def open_allocation_quantity(
    db: Session,
    subscription_id: int,
    *,
    exclude_allocation_id: int | None = None,
) -> int:
    query = db.query(func.coalesce(func.sum(SoftwareAllocation.quantity), 0)).filter(
        SoftwareAllocation.subscription_id == subscription_id,
        SoftwareAllocation.revoked_at.is_(None),
    )
    if exclude_allocation_id is not None:
        query = query.filter(SoftwareAllocation.id != exclude_allocation_id)
    return int(query.scalar() or 0)


def ensure_capacity(subscription: SoftwareSubscription, open_after: int) -> None:
    """Finite plans only. Null seats are unlimited or not seat-based; zero is a real count."""
    seats = subscription.seat_count
    if seats is None:
        return
    if seats == 0:
        raise HTTPException(
            status_code=400,
            detail="This subscription has zero purchased seats, so nothing can be allocated.",
        )
    if open_after > seats:
        raise HTTPException(
            status_code=400,
            detail=(
                f"Not enough seats: {seats} purchased, "
                f"{open_after} would be in use after this change."
            ),
        )


def employee_has_open_software_allocations(db: Session, employee_id: int) -> bool:
    return (
        db.query(SoftwareAllocation.id)
        .filter(
            SoftwareAllocation.employee_id == employee_id,
            SoftwareAllocation.revoked_at.is_(None),
        )
        .first()
        is not None
    )


def employee_has_software_records(db: Session, employee_id: int) -> bool:
    """Any allocation row (open or revoked) or an owned product keeps the employee record."""
    if db.query(SoftwareAllocation.id).filter(SoftwareAllocation.employee_id == employee_id).first():
        return True
    return (
        db.query(SoftwareProduct.id).filter(SoftwareProduct.owner_employee_id == employee_id).first()
        is not None
    )


def _require_allocatable(db: Session, subscription: SoftwareSubscription) -> None:
    if subscription.status in BLOCKED_FOR_NEW_ALLOCATION:
        raise HTTPException(
            status_code=400,
            detail=f"Cannot allocate a {subscription.status.lower()} subscription.",
        )
    product = db.query(SoftwareProduct).filter(SoftwareProduct.id == subscription.product_id).first()
    if product is not None and product.status == "ARCHIVED":
        raise HTTPException(status_code=400, detail="Cannot allocate an archived product.")


def _resolve_target(
    db: Session,
    subscription: SoftwareSubscription,
    body: AllocationCreate | AllocationReassign,
    *,
    default_quantity: int,
) -> _Target:
    target_type = body.target_type
    if body.quantity is not None:
        quantity = body.quantity
    else:
        quantity = 1 if target_type == "EMPLOYEE" else default_quantity
    reject_secret_like(
        {"Label": body.label, "Notes": body.notes, "Department": body.department}
    )

    if target_type == "EMPLOYEE":
        if not body.employee_id:
            raise HTTPException(status_code=400, detail="employee_id is required")
        if quantity != 1:
            raise HTTPException(
                status_code=400, detail="An employee allocation always uses quantity 1"
            )
        employee = (
            db.query(Employee).filter(Employee.id == body.employee_id).with_for_update().one_or_none()
        )
        if not employee or employee.removed_at is not None:
            raise HTTPException(status_code=404, detail="Employee not found")
        if employee.status != "Active":
            raise HTTPException(
                status_code=400, detail="Employee must be Active to receive a software license"
            )
        return _Target("EMPLOYEE", employee.id, None, body.label, 1, body.notes, employee)

    if body.employee_id is not None:
        raise HTTPException(
            status_code=400, detail="employee_id is only allowed for EMPLOYEE allocations"
        )
    if target_type == "DEPARTMENT":
        department = canonical_value(db, Employee.department, body.department)
        if not department:
            raise HTTPException(status_code=400, detail="department is required")
        return _Target("DEPARTMENT", None, department, body.label, quantity, body.notes)
    if target_type == "SERVICE_ACCOUNT":
        if not body.label:
            raise HTTPException(
                status_code=400,
                detail="A service account or environment label is required",
            )
        return _Target("SERVICE_ACCOUNT", None, None, body.label, quantity, body.notes)
    return _Target("ORGANIZATION", None, None, body.label, quantity, body.notes)


def _target_name(target: _Target) -> str:
    if target.target_type == "EMPLOYEE" and target.employee is not None:
        return target.employee.name
    if target.target_type == "DEPARTMENT":
        return f"department {target.department}"
    if target.target_type == "SERVICE_ACCOUNT":
        return f"service account {target.label}"
    return "the organization"


def _reject_duplicate_employee(db: Session, subscription_id: int, target: _Target) -> None:
    if target.target_type != "EMPLOYEE":
        return
    exists = (
        db.query(SoftwareAllocation.id)
        .filter(
            SoftwareAllocation.subscription_id == subscription_id,
            SoftwareAllocation.employee_id == target.employee_id,
            SoftwareAllocation.revoked_at.is_(None),
        )
        .first()
    )
    if exists:
        raise HTTPException(
            status_code=400,
            detail="This employee already holds an open allocation on this subscription.",
        )


def _new_row(subscription: SoftwareSubscription, target: _Target) -> SoftwareAllocation:
    return SoftwareAllocation(
        subscription_id=subscription.id,
        target_type=target.target_type,
        employee_id=target.employee_id,
        department=target.department,
        label=target.label,
        quantity=target.quantity,
        notes=target.notes,
    )


def _metadata(row: SoftwareAllocation, target: _Target) -> dict:
    return {
        "allocation_id": row.id,
        "target_type": target.target_type,
        "employee_id": target.employee_id,
        "department": target.department,
        "label": target.label,
        "quantity": target.quantity,
    }


def _conflict(db: Session, exc: Exception) -> HTTPException:
    db.rollback()
    return HTTPException(status_code=400, detail=CONFLICT_DETAIL)


def allocate(
    db: Session,
    subscription_id: int,
    body: AllocationCreate,
    performed_by: str,
) -> SoftwareAllocation:
    try:
        subscription = lock_subscription(db, subscription_id)
        _require_allocatable(db, subscription)
        target = _resolve_target(db, subscription, body, default_quantity=1)
        _reject_duplicate_employee(db, subscription.id, target)
        open_now = open_allocation_quantity(db, subscription.id)
        ensure_capacity(subscription, open_now + target.quantity)

        row = _new_row(subscription, target)
        db.add(row)
        db.flush()
        append_software_history(
            db,
            product_id=subscription.product_id,
            subscription_id=subscription.id,
            action="ASSIGNED",
            description=(
                f"Allocated {target.quantity} seat(s) of {subscription.plan_name} "
                f"to {_target_name(target)}"
            ),
            performed_by=performed_by,
            event_date=datetime.now(timezone.utc).date(),
            metadata=_metadata(row, target),
        )
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except (IntegrityError, InternalError) as exc:
        raise _conflict(db, exc) from exc
    db.refresh(row)
    return row


def _open_allocation(db: Session, subscription_id: int, allocation_id: int) -> SoftwareAllocation:
    row = (
        db.query(SoftwareAllocation)
        .filter(
            SoftwareAllocation.id == allocation_id,
            SoftwareAllocation.subscription_id == subscription_id,
        )
        .with_for_update()
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="Allocation not found")
    if row.revoked_at is not None:
        raise HTTPException(status_code=400, detail="This allocation is already revoked")
    return row


def reassign(
    db: Session,
    subscription_id: int,
    body: AllocationReassign,
    performed_by: str,
) -> SoftwareAllocation:
    """Revoke the old allocation and insert the new one in a single transaction.

    Capacity uses the post-change total: the old row's quantity is excluded, so a
    one-seat move never needs two seats and never frees one for a competitor.
    """
    try:
        subscription = lock_subscription(db, subscription_id)
        _require_allocatable(db, subscription)
        old = _open_allocation(db, subscription.id, body.allocation_id)
        target = _resolve_target(db, subscription, body, default_quantity=old.quantity)
        if (
            target.target_type == "EMPLOYEE"
            and old.target_type == "EMPLOYEE"
            and old.employee_id == target.employee_id
        ):
            raise HTTPException(
                status_code=400, detail="The seat is already allocated to this employee."
            )
        # An employee other than the one being moved off must not already hold a seat.
        _reject_duplicate_employee(db, subscription.id, target)

        open_after = (
            open_allocation_quantity(db, subscription.id, exclude_allocation_id=old.id)
            + target.quantity
        )
        ensure_capacity(subscription, open_after)

        old.revoked_at = datetime.now(timezone.utc)
        db.flush()
        row = _new_row(subscription, target)
        db.add(row)
        db.flush()
        metadata = _metadata(row, target)
        metadata["revoked_allocation_id"] = old.id
        append_software_history(
            db,
            product_id=subscription.product_id,
            subscription_id=subscription.id,
            action="REASSIGNED",
            description=(
                f"Moved {subscription.plan_name} seat from allocation #{old.id} "
                f"to {_target_name(target)}"
            ),
            performed_by=performed_by,
            event_date=datetime.now(timezone.utc).date(),
            metadata=metadata,
        )
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except (IntegrityError, InternalError) as exc:
        raise _conflict(db, exc) from exc
    db.refresh(row)
    return row


def revoke(
    db: Session,
    subscription_id: int,
    body: AllocationRevoke,
    performed_by: str,
) -> SoftwareAllocation:
    try:
        subscription = lock_subscription(db, subscription_id)
        reject_secret_like({"Notes": body.notes})
        row = _open_allocation(db, subscription.id, body.allocation_id)
        row.revoked_at = datetime.now(timezone.utc)
        if body.notes:
            row.notes = body.notes
        db.flush()
        employee = (
            db.query(Employee).filter(Employee.id == row.employee_id).first()
            if row.employee_id
            else None
        )
        who = (
            employee.name
            if employee
            else row.department or row.label or "the organization"
        )
        append_software_history(
            db,
            product_id=subscription.product_id,
            subscription_id=subscription.id,
            action="REVOKED",
            description=f"Revoked {row.quantity} seat(s) of {subscription.plan_name} from {who}",
            performed_by=performed_by,
            event_date=datetime.now(timezone.utc).date(),
            metadata={
                "allocation_id": row.id,
                "target_type": row.target_type,
                "employee_id": row.employee_id,
                "quantity": row.quantity,
            },
        )
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except (IntegrityError, InternalError) as exc:
        raise _conflict(db, exc) from exc
    db.refresh(row)
    return row
