"""Shared pieces for connecting outside systems: signed requests, the event log,
and outbound delivery with retries. A connector (TasQBerry first) supplies only
what is specific to that system.

Inbound requests are signed: header <prefix>-Timestamp (Unix seconds) and
<prefix>-Signature = "sha256=" + HMAC-SHA256(secret, "<timestamp>." + raw body).
A request older or newer than five minutes is refused, so a captured request cannot
be replayed later.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.integration import IntegrationEvent

MAX_SKEW_SECONDS = 300
RETRY_DELAYS = (timedelta(minutes=1), timedelta(minutes=5), timedelta(minutes=15), timedelta(hours=1))


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def sign(secret: str, timestamp: str, body: bytes) -> str:
    digest = hmac.new(secret.encode(), timestamp.encode() + b"." + body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def verify_signature(secret: str, timestamp: str | None, signature: str | None, body: bytes, *, now: float | None = None) -> str | None:
    """None when the request is genuine, otherwise the reason it is refused."""
    if not secret:
        return "Integration secret is not set on this server"
    if not timestamp or not signature:
        return "Missing signature headers"
    try:
        sent = int(timestamp)
    except ValueError:
        return "Bad timestamp"
    if abs((now if now is not None else time.time()) - sent) > MAX_SKEW_SECONDS:
        return "Request timestamp is too old or in the future"
    if not hmac.compare_digest(sign(secret, timestamp, body), signature.strip()):
        return "Signature does not match"
    return None


def record_inbound(
    db: Session,
    *,
    system: str,
    event_type: str,
    event_id: str,
    external_ticket_id: str | None,
    payload: dict[str, Any] | None,
) -> tuple[IntegrationEvent, bool]:
    """Save an inbound event once. Returns (event, is_new). A redelivery of an event
    that failed before is handed back for another try; one that worked is not."""
    existing = (
        db.query(IntegrationEvent)
        .filter(IntegrationEvent.system == system, IntegrationEvent.direction == "IN", IntegrationEvent.event_id == event_id)
        .with_for_update()
        .first()
    )
    if existing is not None:
        if existing.status == "FAILED":
            existing.attempts += 1
            return existing, True
        return existing, False
    event = IntegrationEvent(
        system=system,
        direction="IN",
        event_type=event_type,
        event_id=event_id,
        external_ticket_id=external_ticket_id,
        payload=payload,
        status="RECEIVED",
        attempts=1,
    )
    db.add(event)
    try:
        with db.begin_nested():
            db.flush()
    except IntegrityError:
        # Two deliveries of the same event arrived together; the other one is handling it.
        existing = (
            db.query(IntegrationEvent)
            .filter(IntegrationEvent.system == system, IntegrationEvent.direction == "IN", IntegrationEvent.event_id == event_id)
            .first()
        )
        return existing, False
    return event, True


def record_rejected(db: Session, *, system: str, event_type: str, reason: str, event_id: str | None = None) -> None:
    """A refused request is logged without its body (it may not be genuine)."""
    db.add(
        IntegrationEvent(
            system=system,
            direction="IN",
            event_type=event_type[:60] or "unknown",
            event_id=None,
            payload={"refused_event_id": (event_id or "")[:120]},
            status="REJECTED",
            last_error=reason[:500],
            processed_at=now_utc(),
        )
    )
    db.commit()


@dataclass
class DeliveryResult:
    ok: bool
    status_code: int | None
    error: str | None
    elapsed_ms: int


def http_json(
    method: str,
    url: str,
    *,
    body: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 10,
) -> DeliveryResult:
    data = json.dumps(body, separators=(",", ":")).encode() if body is not None else None
    request = urllib.request.Request(url, data=data, method=method)
    request.add_header("Content-Type", "application/json")
    request.add_header("User-Agent", "AssetManagementSystem-Integration/1.0")
    for key, value in (headers or {}).items():
        request.add_header(key, value)
    started = time.monotonic()
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 - URL set by an Admin
            code = response.status
    except urllib.error.HTTPError as exc:
        return DeliveryResult(False, exc.code, f"HTTP {exc.code}", int((time.monotonic() - started) * 1000))
    except (urllib.error.URLError, OSError, ValueError) as exc:
        return DeliveryResult(False, None, f"{type(exc).__name__}: {getattr(exc, 'reason', exc)}"[:300], int((time.monotonic() - started) * 1000))
    elapsed = int((time.monotonic() - started) * 1000)
    return DeliveryResult(200 <= code < 300, code, None if 200 <= code < 300 else f"HTTP {code}", elapsed)


def schedule_retry(event: IntegrationEvent, error: str, max_attempts: int) -> None:
    event.last_error = error[:1000]
    if event.attempts >= max_attempts:
        event.status = "FAILED"
        event.next_attempt_at = None
    else:
        event.status = "QUEUED"
        event.next_attempt_at = now_utc() + RETRY_DELAYS[min(event.attempts - 1, len(RETRY_DELAYS) - 1)]
