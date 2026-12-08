"""Asset tickets and the TasQBerry integration (plan item 1)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import or_
from sqlalchemy.orm import Session, joinedload, selectinload

from app.core.database import get_db
from app.core.deps import require_admin, require_read, require_write
from app.models.integration import AssetTicket, IntegrationEvent
from app.models.user import User
from app.services import tasqberry
from app.services import tickets as svc

router = APIRouter(prefix="/api", tags=["tickets"])


class CommentOut(BaseModel):
    id: int
    source: str
    author_name: str | None = None
    body: str
    created_at: datetime

    model_config = {"from_attributes": True}


class TicketOut(BaseModel):
    id: int
    ticket_no: str | None = None
    source: str
    external_system: str | None = None
    external_ticket_id: str | None = None
    external_url: str | None = None
    external_status: str | None = None
    asset_id: int | None = None
    asset_code: str | None = None
    asset_name: str | None = None
    serial_number: str | None = None
    asset_status: str | None = None
    warranty_expiry_date: str | None = None
    holder_department: str | None = None
    employee_id: int | None = None
    employee_name: str | None = None
    reporter_code: str | None = None
    reporter_name: str | None = None
    asset_code_hint: str | None = None
    serial_hint: str | None = None
    title: str
    description: str | None = None
    priority: str
    external_priority: str | None = None
    status: str
    status_label: str
    needs_asset_match: bool
    match_method: str | None = None
    repair_id: int | None = None
    approval_request_id: int | None = None
    resolution: str | None = None
    resolved_at: datetime | None = None
    closed_at: datetime | None = None
    created_by: str | None = None
    created_at: datetime
    updated_at: datetime
    comments: list[CommentOut] = []


class TicketIn(BaseModel):
    title: str = Field(min_length=3, max_length=300)
    description: str | None = Field(None, max_length=10000)
    asset_id: int | None = None
    employee_id: int | None = None
    priority: str = "NORMAL"


class StatusIn(BaseModel):
    status: str
    comment: str | None = Field(None, max_length=4000)
    resolution: str | None = Field(None, max_length=4000)


class MatchIn(BaseModel):
    asset_id: int


class RepairLinkIn(BaseModel):
    repair_id: int


class CommentIn(BaseModel):
    body: str = Field(min_length=1, max_length=4000)


class EventOut(BaseModel):
    id: int
    system: str
    direction: str
    event_type: str
    event_id: str | None = None
    external_ticket_id: str | None = None
    ticket_id: int | None = None
    payload: dict[str, Any] | None = None
    status: str
    attempts: int
    last_error: str | None = None
    next_attempt_at: datetime | None = None
    processed_at: datetime | None = None
    created_at: datetime

    model_config = {"from_attributes": True}


class TasqberrySettingsIn(BaseModel):
    enabled: bool = False
    base_url: str = Field("", max_length=300)
    status_path: str = Field("", max_length=200)
    health_path: str = Field("/health", max_length=200)
    timeout_seconds: int = Field(10, ge=2, le=60)
    max_attempts: int = Field(5, ge=1, le=10)
    status_map: dict[str, str] = {}


def _out(ticket: AssetTicket) -> TicketOut:
    asset = ticket.asset
    holder = None
    if ticket.employee is not None:
        holder = ticket.employee.department
    return TicketOut(
        **{k: getattr(ticket, k) for k in TicketOut.model_fields if hasattr(AssetTicket, k) and k != "comments"},
        asset_code=asset.asset_code if asset else None,
        asset_name=f"{asset.brand} {asset.model}" if asset else None,
        serial_number=asset.serial_number if asset else None,
        asset_status=asset.status if asset else None,
        warranty_expiry_date=asset.warranty_expiry_date.isoformat() if asset and asset.warranty_expiry_date else None,
        holder_department=holder,
        employee_name=ticket.employee.name if ticket.employee else None,
        status_label=svc.STATUS_LABELS[ticket.status],
        comments=[CommentOut.model_validate(c) for c in ticket.comments],
    )


def _query(db: Session):
    return db.query(AssetTicket).options(
        joinedload(AssetTicket.asset), joinedload(AssetTicket.employee), selectinload(AssetTicket.comments)
    )


def _reload(db: Session, ticket_id: int) -> TicketOut:
    return _out(_query(db).filter(AssetTicket.id == ticket_id).one())


# ---------------------------------------------------------------------- tickets


@router.get("/tickets", response_model=list[TicketOut])
def list_tickets(
    status: str | None = Query(default=None),
    needs_match: bool | None = Query(default=None),
    open_only: bool = Query(default=False),
    q: str | None = Query(default=None),
    asset_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
    _: User = Depends(require_read("tickets")),
):
    query = _query(db)
    if asset_id is not None:
        # The asset page lists the tickets raised for that asset.
        query = query.filter(AssetTicket.asset_id == asset_id)
    if status:
        query = query.filter(AssetTicket.status == status.upper())
    if open_only:
        query = query.filter(AssetTicket.status.in_(svc.OPEN_STATUSES))
    if needs_match is not None:
        query = query.filter(AssetTicket.needs_asset_match.is_(needs_match))
    if q and q.strip():
        like = f"%{q.strip()}%"
        query = query.filter(
            or_(AssetTicket.title.ilike(like), AssetTicket.ticket_no.ilike(like), AssetTicket.external_ticket_id.ilike(like), AssetTicket.reporter_name.ilike(like))
        )
    return [_out(t) for t in query.order_by(AssetTicket.created_at.desc()).limit(500).all()]


@router.get("/tickets/{ticket_id}", response_model=TicketOut)
def get_ticket(ticket_id: int, db: Session = Depends(get_db), _: User = Depends(require_read("tickets"))):
    svc.load(db, ticket_id)
    return _reload(db, ticket_id)


@router.post("/tickets", response_model=TicketOut, status_code=201)
def create_ticket(body: TicketIn, db: Session = Depends(get_db), user: User = Depends(require_write("tickets"))):
    ticket = svc.create_ticket(db, body.model_dump(), by=user.full_name)
    db.commit()
    return _reload(db, ticket.id)


@router.post("/tickets/{ticket_id}/status", response_model=TicketOut)
def change_status(ticket_id: int, body: StatusIn, db: Session = Depends(get_db), user: User = Depends(require_write("tickets"))):
    ticket = svc.load(db, ticket_id, lock=True)
    svc.set_status(db, ticket, body.status, by=user.full_name, comment=body.comment, resolution=body.resolution)
    db.commit()
    return _reload(db, ticket_id)


@router.post("/tickets/{ticket_id}/match", response_model=TicketOut)
def match(ticket_id: int, body: MatchIn, db: Session = Depends(get_db), user: User = Depends(require_write("tickets"))):
    ticket = svc.load(db, ticket_id, lock=True)
    svc.assign_asset(db, ticket, body.asset_id, by=user.full_name)
    db.commit()
    return _reload(db, ticket_id)


@router.post("/tickets/{ticket_id}/link-repair", response_model=TicketOut)
def link_repair(ticket_id: int, body: RepairLinkIn, db: Session = Depends(get_db), user: User = Depends(require_write("tickets"))):
    ticket = svc.load(db, ticket_id, lock=True)
    svc.link_repair(db, ticket, body.repair_id, by=user.full_name)
    db.commit()
    return _reload(db, ticket_id)


@router.post("/tickets/{ticket_id}/comments", response_model=TicketOut)
def comment(ticket_id: int, body: CommentIn, db: Session = Depends(get_db), user: User = Depends(require_write("tickets"))):
    ticket = svc.load(db, ticket_id, lock=True)
    svc.add_comment(db, ticket, body.body, by=user.full_name)
    db.commit()
    return _reload(db, ticket_id)


# ------------------------------------------------------------------- TasQBerry


@router.post("/integrations/tasqberry/events")
async def tasqberry_webhook(request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Signed webhook from TasQBerry. No sign-in: the HMAC signature is the authentication."""
    body = await request.body()
    if len(body) > 256 * 1024:
        raise HTTPException(status_code=413, detail="Payload too large")
    return tasqberry.receive(
        db,
        body=body,
        timestamp=request.headers.get("x-tasqberry-timestamp"),
        signature=request.headers.get("x-tasqberry-signature"),
        event_id=request.headers.get("x-tasqberry-event-id"),
    )


@router.get("/integrations/tasqberry/settings")
def read_tasqberry(db: Session = Depends(get_db), _: User = Depends(require_admin)):
    return tasqberry.public_settings(db)


@router.put("/integrations/tasqberry/settings")
def write_tasqberry(body: TasqberrySettingsIn, db: Session = Depends(get_db), user: User = Depends(require_admin)):
    return tasqberry.save_settings(db, body.model_dump(), user.full_name)


@router.post("/integrations/tasqberry/test")
def test_tasqberry(db: Session = Depends(get_db), _: User = Depends(require_admin)):
    return tasqberry.test_connection(db)


@router.get("/integrations/events", response_model=list[EventOut])
def integration_events(
    system: str | None = Query(default=None),
    status: str | None = Query(default=None),
    direction: str | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=1000),
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    query = db.query(IntegrationEvent)
    if system:
        query = query.filter(IntegrationEvent.system == system.upper())
    if status:
        query = query.filter(IntegrationEvent.status == status.upper())
    if direction:
        query = query.filter(IntegrationEvent.direction == direction.upper())
    return query.order_by(IntegrationEvent.id.desc()).limit(limit).all()


@router.post("/integrations/events/{event_id}/retry", response_model=EventOut)
def retry_event(event_id: int, db: Session = Depends(get_db), _: User = Depends(require_admin)):
    event = db.get(IntegrationEvent, event_id)
    if event is None:
        raise HTTPException(status_code=404, detail="Event not found")
    return tasqberry.retry(db, event)
