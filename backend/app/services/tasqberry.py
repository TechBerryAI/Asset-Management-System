"""TasQBerry connector (plan item 1).

What is real and what is proposed
- Field names, statuses (OPEN, IN_PROGRESS, ON_HOLD, COMPLETED, REOPENED, FORWARDED)
  and severities (P1-P4) are taken from the TasQBerry code (Ticket_Management).
- TasQBerry does not yet send webhooks or accept status updates from other systems.
  The inbound event format and the outbound status call below are the contract we
  propose (docs/TASQBERRY_INTEGRATION_GUIDE.md). Outbound updates are HELD, not sent,
  until an Admin sets TasQBerry's URL and the endpoint exists.

Secrets live in backend/.env: TASQBERRY_WEBHOOK_SECRET (signs both directions) and
TASQBERRY_API_TOKEN (bearer token for calls to TasQBerry).
"""

from __future__ import annotations

import copy
import json
import time
from datetime import datetime
from typing import Any, Literal

from fastapi import HTTPException
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.orm import Session

from app.core.actor import acting_as
from app.core.config import get_settings
from app.models.integration import AssetTicket, IntegrationEvent
from app.services import integration_core as core
from app.services import tickets as ticket_svc
from app.services.app_settings import get_setting, put_setting
from app.services.audit_trail import log_event

SYSTEM = "TASQBERRY"
SETTING_KEY = "integration_tasqberry"
TASQBERRY_STATUSES = ("OPEN", "IN_PROGRESS", "ON_HOLD", "COMPLETED")
DEFAULT_SETTINGS: dict[str, Any] = {
    "enabled": False,
    "base_url": "",
    # To be agreed with the TasQBerry team; empty means outbound updates are held.
    "status_path": "",
    "health_path": "/health",
    "timeout_seconds": 10,
    "max_attempts": 5,
    # This system's status -> the status shown in TasQBerry.
    "status_map": {
        "NEW": "OPEN",
        "UNDER_DIAGNOSIS": "IN_PROGRESS",
        "SENT_TO_VENDOR": "IN_PROGRESS",
        "IN_REPAIR": "IN_PROGRESS",
        "WAITING_APPROVAL": "ON_HOLD",
        "RESOLVED": "COMPLETED",
        "CLOSED": "COMPLETED",
    },
}
SEVERITY_TO_PRIORITY = {"P1": "CRITICAL", "P2": "HIGH", "P3": "NORMAL", "P4": "LOW"}
URGENCY_TO_PRIORITY = {"IMMEDIATE": "CRITICAL", "HIGH": "HIGH", "NORMAL": "NORMAL", "LOW": "LOW"}


class TQTicket(BaseModel):
    id: str = Field(min_length=1, max_length=100)
    title: str | None = Field(None, max_length=300)
    description: str | None = Field(None, max_length=10000)
    status: str | None = Field(None, max_length=30)
    severity: str | None = Field(None, max_length=10)
    impact: str | None = Field(None, max_length=30)
    urgency: str | None = Field(None, max_length=30)
    employeeId: str | None = Field(None, max_length=50)
    employeeName: str | None = Field(None, max_length=255)
    employeeEmail: str | None = Field(None, max_length=255)
    departmentCode: str | None = Field(None, max_length=50)
    assetCode: str | None = Field(None, max_length=50)
    serialNumber: str | None = Field(None, max_length=100)
    url: str | None = Field(None, max_length=500)


class TQComment(BaseModel):
    id: str = Field(min_length=1, max_length=100)
    author: str | None = Field(None, max_length=255)
    body: str = Field(min_length=1, max_length=4000)


class TQEvent(BaseModel):
    event: Literal["ticket.created", "ticket.updated", "ticket.status_changed", "ticket.comment_added"]
    ticket: TQTicket
    comment: TQComment | None = None
    occurredAt: datetime | None = None


# --------------------------------------------------------------------- settings


def settings(db: Session) -> dict[str, Any]:
    return get_setting(db, SETTING_KEY, DEFAULT_SETTINGS)


def public_settings(db: Session) -> dict[str, Any]:
    values = settings(db)
    env = get_settings()
    values["webhook_secret_set"] = bool(env.tasqberry_webhook_secret)
    values["api_token_set"] = bool(env.tasqberry_api_token)
    values["outbound_ready"] = _outbound_ready(values)
    values["webhook_path"] = "/api/integrations/tasqberry/events"
    return values


def save_settings(db: Session, values: dict[str, Any], by: str) -> dict[str, Any]:
    clean = copy.deepcopy(DEFAULT_SETTINGS)
    clean["enabled"] = bool(values.get("enabled", False))
    base = str(values.get("base_url") or "").strip().rstrip("/")
    if base and not base.startswith(("http://", "https://")):
        raise HTTPException(status_code=400, detail="TasQBerry URL must start with http:// or https://")
    clean["base_url"] = base
    for key in ("status_path", "health_path"):
        path = str(values.get(key) or "").strip()
        if path and not path.startswith("/"):
            raise HTTPException(status_code=400, detail=f"{key.replace('_', ' ').capitalize()} must start with /")
        clean[key] = path
    clean["timeout_seconds"] = max(2, min(60, int(values.get("timeout_seconds") or 10)))
    clean["max_attempts"] = max(1, min(10, int(values.get("max_attempts") or 5)))
    status_map = values.get("status_map") or {}
    for status in clean["status_map"]:
        target = str(status_map.get(status, clean["status_map"][status])).upper()
        if target not in TASQBERRY_STATUSES:
            raise HTTPException(status_code=400, detail=f"{status} must map to one of {', '.join(TASQBERRY_STATUSES)}")
        clean["status_map"][status] = target
    for secret in ("webhook_secret", "api_token"):
        if secret in values:
            raise HTTPException(status_code=400, detail="Secrets are set in backend/.env, not here")
    put_setting(db, SETTING_KEY, clean, by)
    log_event(db, "SETTINGS_CHANGED", entity_type="setting", scope=("setting", None), summary="Changed TasQBerry integration settings", performed_by=by)
    db.commit()
    return public_settings(db)


def _outbound_ready(values: dict[str, Any]) -> bool:
    return bool(values["enabled"] and values["base_url"] and values["status_path"] and get_settings().tasqberry_api_token)


# ---------------------------------------------------------------------- inbound


def _priority(ticket: TQTicket) -> tuple[str, str | None]:
    severity = (ticket.severity or "").upper()
    if severity in SEVERITY_TO_PRIORITY:
        return SEVERITY_TO_PRIORITY[severity], severity
    return URGENCY_TO_PRIORITY.get((ticket.urgency or "").upper(), "NORMAL"), severity or None


def _stored_payload(event: TQEvent) -> dict[str, Any]:
    """Keep what this system uses; the employee's email is used to match and then dropped."""
    data = event.model_dump(mode="json")
    data["ticket"].pop("employeeEmail", None)
    if data["ticket"].get("description"):
        data["ticket"]["description"] = data["ticket"]["description"][:2000]
    return data


def receive(db: Session, *, body: bytes, timestamp: str | None, signature: str | None, event_id: str | None) -> dict[str, Any]:
    values = settings(db)
    if not values["enabled"]:
        raise HTTPException(status_code=503, detail="The TasQBerry integration is switched off")
    reason = core.verify_signature(get_settings().tasqberry_webhook_secret, timestamp, signature, body)
    if reason:
        core.record_rejected(db, system=SYSTEM, event_type="unverified", reason=reason, event_id=event_id)
        raise HTTPException(status_code=401, detail=reason)
    if not event_id or len(event_id) > 120:
        core.record_rejected(db, system=SYSTEM, event_type="unidentified", reason="Missing X-TasQBerry-Event-Id")
        raise HTTPException(status_code=400, detail="Missing X-TasQBerry-Event-Id header")
    try:
        event = TQEvent.model_validate(json.loads(body or b"{}"))
    except (ValueError, ValidationError) as exc:
        core.record_rejected(db, system=SYSTEM, event_type="invalid", reason=f"Invalid payload: {str(exc)[:300]}", event_id=event_id)
        raise HTTPException(status_code=422, detail="Payload does not match the agreed format") from exc

    row, is_new = core.record_inbound(
        db,
        system=SYSTEM,
        event_type=event.event,
        event_id=event_id,
        external_ticket_id=event.ticket.id,
        payload=_stored_payload(event),
    )
    if not is_new:
        db.commit()
        return {"status": "duplicate", "ticket_no": _ticket_no(db, row.ticket_id)}
    try:
        with acting_as("tasqberry"):
            ticket = _apply(db, event)
        row.status = "PROCESSED"
        row.ticket_id = ticket.id if ticket else None
        row.processed_at = core.now_utc()
        row.last_error = None
        db.commit()
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001 - recorded, and TasQBerry may resend
        db.rollback()
        failed = (
            db.query(IntegrationEvent)
            .filter(IntegrationEvent.system == SYSTEM, IntegrationEvent.direction == "IN", IntegrationEvent.event_id == event_id)
            .first()
        )
        if failed is None:
            failed = IntegrationEvent(system=SYSTEM, direction="IN", event_type=event.event, event_id=event_id, external_ticket_id=event.ticket.id, payload=_stored_payload(event), status="FAILED", attempts=1)
            db.add(failed)
        failed.status = "FAILED"
        failed.last_error = f"{type(exc).__name__}: {exc}"[:1000]
        db.commit()
        raise HTTPException(status_code=500, detail="Event could not be processed; it was logged and can be resent") from exc
    return {"status": "processed", "ticket_no": ticket.ticket_no if ticket else None}


def _ticket_no(db: Session, ticket_id: int | None) -> str | None:
    ticket = db.get(AssetTicket, ticket_id) if ticket_id else None
    return ticket.ticket_no if ticket else None


def _find(db: Session, external_id: str) -> AssetTicket | None:
    return (
        db.query(AssetTicket)
        .filter(AssetTicket.external_system == SYSTEM, AssetTicket.external_ticket_id == external_id)
        .with_for_update()
        .first()
    )


def _apply(db: Session, event: TQEvent) -> AssetTicket | None:
    data = event.ticket
    ticket = _find(db, data.id)
    priority, severity = _priority(data)
    if ticket is None:
        asset, employee, method = ticket_svc.match_asset(
            db, asset_code=data.assetCode, serial=data.serialNumber, employee_code=data.employeeId, employee_email=data.employeeEmail
        )
        ticket = ticket_svc.create_ticket(
            db,
            {
                "external_system": SYSTEM,
                "external_ticket_id": data.id,
                "external_url": data.url,
                "external_status": (data.status or "OPEN").upper(),
                "external_priority": severity,
                "asset_id": asset.id if asset else None,
                "employee_id": employee.id if employee else None,
                "reporter_code": data.employeeId,
                "reporter_name": data.employeeName,
                "asset_code_hint": data.assetCode,
                "serial_hint": data.serialNumber,
                "title": data.title or "Asset issue from TasQBerry",
                "description": data.description,
                "priority": priority,
                "match_method": method,
            },
            by=data.employeeName or "TasQBerry",
            source="TASQBERRY",
        )
        if event.event == "ticket.created":
            return ticket
    if event.event == "ticket.updated":
        if data.title:
            ticket.title = data.title[:300]
        if data.description is not None:
            ticket.description = data.description
        ticket.priority, ticket.external_priority = priority, severity or ticket.external_priority
    if event.event in ("ticket.updated", "ticket.status_changed") and data.status:
        external = data.status.upper()
        changed = external != (ticket.external_status or "")
        ticket.external_status = external
        if changed:
            ticket_svc.add_comment(db, ticket, f"TasQBerry status is now {external}.", by="TasQBerry", source="tasqberry")
        # The employee reopening the issue is the one status TasQBerry may drive here.
        if external == "REOPENED" and ticket.status in ("RESOLVED", "CLOSED"):
            ticket_svc.set_status(db, ticket, "UNDER_DIAGNOSIS", by=data.employeeName or "TasQBerry", comment="Reopened in TasQBerry")
    if event.event == "ticket.comment_added" and event.comment is not None:
        ticket_svc.add_comment(
            db, ticket, event.comment.body, by=event.comment.author or "TasQBerry", source="tasqberry", external_comment_id=event.comment.id
        )
    return ticket


# --------------------------------------------------------------------- outbound


def queue_status_update(db: Session, ticket: AssetTicket, *, comment: str | None) -> IntegrationEvent:
    values = settings(db)
    payload = {
        "externalTicketId": ticket.external_ticket_id,
        "assetManagementTicketNo": ticket.ticket_no,
        "status": values["status_map"].get(ticket.status, "IN_PROGRESS"),
        "assetManagementStatus": ticket.status,
        "comment": (comment or "").strip()[:500] or None,
        "resolution": (ticket.resolution or "")[:1000] or None if ticket.status in ("RESOLVED", "CLOSED") else None,
        "occurredAt": core.now_utc().isoformat(),
    }
    event = IntegrationEvent(
        system=SYSTEM,
        direction="OUT",
        event_type="ticket.status_update",
        external_ticket_id=ticket.external_ticket_id,
        ticket_id=ticket.id,
        payload=payload,
        status="QUEUED" if _outbound_ready(values) else "HELD",
        next_attempt_at=core.now_utc(),
        last_error=None if _outbound_ready(values) else "Held: TasQBerry URL, status path or API token not set",
    )
    db.add(event)
    return event


def deliver(db: Session, event: IntegrationEvent, *, sender=None) -> bool:
    sender = sender or core.http_json
    values = settings(db)
    if not _outbound_ready(values):
        event.status = "HELD"
        event.last_error = "Held: TasQBerry URL, status path or API token not set"
        return False
    body = event.payload or {}
    raw = json.dumps(body, separators=(",", ":")).encode()
    stamp = str(int(time.time()))
    headers = {
        "Authorization": f"Bearer {get_settings().tasqberry_api_token}",
        "X-AssetManagement-Timestamp": stamp,
        "X-AssetManagement-Signature": core.sign(get_settings().tasqberry_webhook_secret or "", stamp, raw),
        "X-AssetManagement-Event-Id": f"am-out-{event.id}",
    }
    event.attempts += 1
    result = sender("POST", values["base_url"] + values["status_path"], body=body, headers=headers, timeout=values["timeout_seconds"])
    if result.ok:
        event.status = "SENT"
        event.processed_at = core.now_utc()
        event.last_error = None
        event.next_attempt_at = None
        return True
    core.schedule_retry(event, result.error or "Delivery failed", int(values["max_attempts"]))
    return False


def process_outbound(db: Session, *, sender=None, limit: int = 50) -> int:
    rows = (
        db.query(IntegrationEvent)
        .filter(
            IntegrationEvent.system == SYSTEM,
            IntegrationEvent.direction == "OUT",
            IntegrationEvent.status == "QUEUED",
            IntegrationEvent.next_attempt_at <= core.now_utc(),
        )
        .order_by(IntegrationEvent.id)
        .with_for_update(skip_locked=True)
        .limit(limit)
        .all()
    )
    sent = 0
    for row in rows:
        if deliver(db, row, sender=sender):
            sent += 1
        db.commit()
    return sent


def retry(db: Session, event: IntegrationEvent) -> IntegrationEvent:
    if event.direction != "OUT" or event.status not in ("FAILED", "HELD", "QUEUED"):
        raise HTTPException(status_code=400, detail="Only an outbound update that failed or was held can be retried")
    event.status = "QUEUED"
    event.attempts = 0
    event.next_attempt_at = core.now_utc()
    db.flush()
    deliver(db, event)
    db.commit()
    return event


def reconcile(db: Session) -> int:
    """Hourly: release held updates once TasQBerry is configured."""
    if not _outbound_ready(settings(db)):
        return 0
    held = (
        db.query(IntegrationEvent)
        .filter(IntegrationEvent.system == SYSTEM, IntegrationEvent.direction == "OUT", IntegrationEvent.status == "HELD")
        .all()
    )
    for event in held:
        event.status = "QUEUED"
        event.next_attempt_at = core.now_utc()
        event.last_error = None
    db.commit()
    return len(held)


def test_connection(db: Session, *, sender=None) -> dict[str, Any]:
    sender = sender or core.http_json
    values = settings(db)
    if not values["base_url"]:
        return {"ok": False, "error": "Set the TasQBerry URL first", "status_code": None, "elapsed_ms": 0}
    result = sender("GET", values["base_url"] + (values["health_path"] or "/health"), timeout=values["timeout_seconds"])
    return {"ok": result.ok, "error": result.error, "status_code": result.status_code, "elapsed_ms": result.elapsed_ms}
