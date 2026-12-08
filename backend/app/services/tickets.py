"""Asset tickets (plan item 1): an asset issue raised here or in TasQBerry.

Once a ticket exists, this system owns its status; TasQBerry owns the employee's
comments. Every status change made here is sent back to the source system (unless
the change itself came from that system, which prevents an update loop).
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session, selectinload

from app.core.actor import current_source
from app.models.asset import Asset, AssetAssignment, AssetRepair
from app.models.employee import Employee
from app.models.integration import TICKET_PRIORITIES, TICKET_STATUSES, AssetTicket, AssetTicketComment
from app.services.audit_trail import log_event
from app.services.references import reference_no

STATUS_LABELS = {
    "NEW": "New",
    "UNDER_DIAGNOSIS": "Under diagnosis",
    "SENT_TO_VENDOR": "Sent to vendor",
    "IN_REPAIR": "In repair",
    "WAITING_APPROVAL": "Waiting for approval",
    "RESOLVED": "Resolved",
    "CLOSED": "Closed",
}
OPEN_STATUSES = {"NEW", "UNDER_DIAGNOSIS", "SENT_TO_VENDOR", "IN_REPAIR", "WAITING_APPROVAL"}
# Moves allowed from each status. Reopening goes back to diagnosis.
ALLOWED = {
    "NEW": {"UNDER_DIAGNOSIS", "SENT_TO_VENDOR", "IN_REPAIR", "WAITING_APPROVAL", "RESOLVED", "CLOSED"},
    "UNDER_DIAGNOSIS": {"SENT_TO_VENDOR", "IN_REPAIR", "WAITING_APPROVAL", "RESOLVED", "CLOSED"},
    "SENT_TO_VENDOR": {"UNDER_DIAGNOSIS", "IN_REPAIR", "WAITING_APPROVAL", "RESOLVED", "CLOSED"},
    "IN_REPAIR": {"UNDER_DIAGNOSIS", "SENT_TO_VENDOR", "WAITING_APPROVAL", "RESOLVED", "CLOSED"},
    "WAITING_APPROVAL": {"UNDER_DIAGNOSIS", "SENT_TO_VENDOR", "IN_REPAIR", "RESOLVED", "CLOSED"},
    "RESOLVED": {"CLOSED", "UNDER_DIAGNOSIS"},
    "CLOSED": {"UNDER_DIAGNOSIS"},
}


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _bad(detail: str, code: int = 400) -> HTTPException:
    return HTTPException(status_code=code, detail=detail)


def load(db: Session, ticket_id: int, *, lock: bool = False) -> AssetTicket:
    query = db.query(AssetTicket).options(selectinload(AssetTicket.comments)).filter(AssetTicket.id == ticket_id)
    if lock:
        query = query.with_for_update()
    ticket = query.first()
    if ticket is None:
        raise _bad("Ticket not found", 404)
    return ticket


def _log(db: Session, ticket: AssetTicket, action: str, summary: str, by: str | None, *, reason: str | None = None) -> None:
    log_event(
        db,
        action,
        entity_type="ticket",
        entity_id=ticket.id,
        scope=("asset", ticket.asset_id) if ticket.asset_id else ("ticket", ticket.id),
        asset_id=ticket.asset_id,
        summary=summary,
        reason=reason,
        reference_no=ticket.ticket_no,
        performed_by=by,
        details={"status": ticket.status, "external_ticket_id": ticket.external_ticket_id},
    )


# ------------------------------------------------------------------ asset match


def match_asset(
    db: Session, *, asset_code: str | None, serial: str | None, employee_code: str | None, employee_email: str | None = None
) -> tuple[Asset | None, Employee | None, str | None]:
    """Asset code first, then serial number, then the one asset the employee holds."""
    employee = None
    if employee_code:
        employee = db.query(Employee).filter(func.lower(Employee.employee_code) == employee_code.strip().lower()).first()
    if employee is None and employee_email:
        employee = db.query(Employee).filter(func.lower(Employee.email) == employee_email.strip().lower()).first()
    if asset_code and asset_code.strip():
        asset = db.query(Asset).filter(func.lower(Asset.asset_code) == asset_code.strip().lower()).first()
        if asset is not None:
            return asset, employee, "asset_code"
    if serial and serial.strip():
        asset = db.query(Asset).filter(func.lower(Asset.serial_number) == serial.strip().lower()).first()
        if asset is not None:
            return asset, employee, "serial_number"
    if employee is not None:
        held = (
            db.query(Asset)
            .join(AssetAssignment, AssetAssignment.asset_id == Asset.id)
            .filter(AssetAssignment.employee_id == employee.id, AssetAssignment.returned_date.is_(None))
            .all()
        )
        if len(held) == 1:
            return held[0], employee, "employee_single_asset"
    return None, employee, None


# ---------------------------------------------------------------------- actions


def create_ticket(db: Session, data: dict[str, Any], *, by: str, source: str = "MANUAL") -> AssetTicket:
    priority = (data.get("priority") or "NORMAL").upper()
    if priority not in TICKET_PRIORITIES:
        raise _bad("Priority must be low, normal, high or critical")
    ticket = AssetTicket(
        source=source,
        external_system=data.get("external_system"),
        external_ticket_id=data.get("external_ticket_id"),
        external_url=data.get("external_url"),
        external_status=data.get("external_status"),
        external_priority=data.get("external_priority"),
        asset_id=data.get("asset_id"),
        employee_id=data.get("employee_id"),
        reporter_code=data.get("reporter_code"),
        reporter_name=data.get("reporter_name"),
        asset_code_hint=data.get("asset_code_hint"),
        serial_hint=data.get("serial_hint"),
        title=(data.get("title") or "").strip()[:300] or "Asset issue",
        description=(data.get("description") or "").strip() or None,
        priority=priority,
        status="NEW",
        needs_asset_match=data.get("asset_id") is None,
        match_method=data.get("match_method"),
        created_by=by,
    )
    db.add(ticket)
    db.flush()
    ticket.ticket_no = reference_no("ticket", ticket.id)
    origin = f" from {ticket.external_system} ticket {ticket.external_ticket_id}" if ticket.external_system else ""
    _log(db, ticket, "TICKET_CREATED", f"Ticket {ticket.ticket_no} opened{origin}: {ticket.title}", by)
    return ticket


def set_status(db: Session, ticket: AssetTicket, status: str, *, by: str, comment: str | None = None, resolution: str | None = None) -> AssetTicket:
    status = status.upper()
    if status not in TICKET_STATUSES:
        raise _bad("Unknown ticket status")
    if status == ticket.status:
        return ticket
    if status not in ALLOWED[ticket.status]:
        raise _bad(f"A {STATUS_LABELS[ticket.status].lower()} ticket cannot move to {STATUS_LABELS[status].lower()}")
    if status in ("RESOLVED", "CLOSED") and ticket.asset_id is None:
        raise _bad("Match the ticket to an asset before resolving it")
    if status == "RESOLVED":
        text = (resolution or comment or "").strip()
        if not text:
            raise _bad("Describe the resolution")
        ticket.resolution = text
        ticket.resolved_at = now_utc()
    if status == "CLOSED":
        ticket.closed_at = now_utc()
    if status == "UNDER_DIAGNOSIS" and ticket.status in ("RESOLVED", "CLOSED"):
        ticket.resolved_at = None
        ticket.closed_at = None
    previous = ticket.status
    ticket.status = status
    if comment and comment.strip():
        db.add(AssetTicketComment(ticket_id=ticket.id, source="web" if current_source() != "tasqberry" else "tasqberry", author_name=by, body=comment.strip()[:4000]))
    _log(db, ticket, "TICKET_STATUS_CHANGED", f"{ticket.ticket_no}: {STATUS_LABELS[previous]} → {STATUS_LABELS[status]}", by, reason=comment)
    _sync_out(db, ticket, comment=comment)
    return ticket


def _sync_out(db: Session, ticket: AssetTicket, *, comment: str | None) -> None:
    """Tell the source system, unless this change came from it."""
    if ticket.external_system == "TASQBERRY" and current_source() != "tasqberry":
        from app.services import tasqberry

        tasqberry.queue_status_update(db, ticket, comment=comment)


def assign_asset(db: Session, ticket: AssetTicket, asset_id: int, *, by: str) -> AssetTicket:
    asset = db.get(Asset, asset_id)
    if asset is None:
        raise _bad("Asset not found", 404)
    ticket.asset_id = asset.id
    ticket.needs_asset_match = False
    ticket.match_method = "manual"
    _log(db, ticket, "TICKET_ASSET_MATCHED", f"{ticket.ticket_no} matched to {asset.asset_code}", by)
    return ticket


def link_repair(db: Session, ticket: AssetTicket, repair_id: int, *, by: str) -> AssetTicket:
    repair = db.get(AssetRepair, repair_id)
    if repair is None:
        raise _bad("Repair not found", 404)
    if ticket.asset_id is None:
        assign_asset(db, ticket, repair.asset_id, by=by)
    if repair.asset_id != ticket.asset_id:
        raise _bad("That repair is for a different asset")
    ticket.repair_id = repair.id
    _log(db, ticket, "TICKET_REPAIR_LINKED", f"{ticket.ticket_no} linked to repair {reference_no('repair', repair.id)}", by)
    if ticket.status in ("NEW", "UNDER_DIAGNOSIS"):
        set_status(db, ticket, "IN_REPAIR", by=by, comment=f"Repair {reference_no('repair', repair.id)} opened")
    return ticket


def add_comment(db: Session, ticket: AssetTicket, body: str, *, by: str, source: str = "web", external_comment_id: str | None = None) -> AssetTicketComment | None:
    body = (body or "").strip()
    if not body:
        raise _bad("Write a comment")
    if external_comment_id:
        exists = (
            db.query(AssetTicketComment)
            .filter(AssetTicketComment.ticket_id == ticket.id, AssetTicketComment.external_comment_id == external_comment_id)
            .first()
        )
        if exists:
            return None
    row = AssetTicketComment(ticket_id=ticket.id, source=source, external_comment_id=external_comment_id, author_name=by, body=body[:4000])
    db.add(row)
    _log(db, ticket, "TICKET_COMMENT", f"Comment on {ticket.ticket_no} from {by}", by)
    return row
