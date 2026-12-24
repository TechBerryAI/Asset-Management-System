"""Read-only access to the audit trail. There is deliberately no write, edit or delete route."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import or_
from sqlalchemy.orm import Query as OrmQuery
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import require_read
from app.models.asset import Asset
from app.models.audit_log import AUDIT_SOURCES, AuditLog
from app.models.user import User
from app.routers.reports import _xlsx_response
from app.services.audit_trail import redact_changes, redact_sensitive
from app.schemas.audit_log import AssetAuditHistory, AuditFacets, AuditPage, AuditRecordOut

router = APIRouter(prefix="/api", tags=["audit"])

IST = timezone(timedelta(hours=5, minutes=30))
EXPORT_LIMIT = 50_000
HISTORY_LIMIT = 2_000


def ist_start(day: date) -> datetime:
    return datetime.combine(day, time.min, tzinfo=IST)


def format_ist(value: datetime | None) -> str:
    if value is None:
        return ""
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(IST).strftime("%d/%m/%Y %H:%M:%S")


def audit_out(row: AuditLog, codes: dict[int, str]) -> AuditRecordOut:
    return AuditRecordOut(
        id=row.id,
        created_at=row.created_at,
        entity_type=row.entity_type,
        entity_id=row.entity_id,
        asset_id=row.asset_id,
        asset_code=codes.get(row.asset_id) if row.asset_id else None,
        action=row.action,
        summary=row.summary,
        changes=redact_changes(row.changes),
        reason=row.reason,
        details=redact_sensitive(row.details) if row.details else None,
        actor_user_id=row.actor_user_id,
        actor_name=row.actor_name,
        actor_email=row.actor_email,
        source=row.source,
        reference_no=row.reference_no,
        file_ids=row.file_ids or [],
    )


def asset_codes(db: Session, rows: list[AuditLog]) -> dict[int, str]:
    ids = {r.asset_id for r in rows if r.asset_id}
    if not ids:
        return {}
    return dict(db.query(Asset.id, Asset.asset_code).filter(Asset.id.in_(ids)).all())


def _filtered(
    db: Session,
    *,
    asset_id: int | None,
    asset_code: str | None,
    entity_type: str | None,
    action: str | None,
    actor: str | None,
    source: str | None,
    q: str | None,
    date_from: date | None,
    date_to: date | None,
) -> OrmQuery:
    query = db.query(AuditLog)
    if asset_code and asset_code.strip():
        match = db.query(Asset.id).filter(Asset.asset_code.ilike(asset_code.strip())).first()
        if match is None:
            return query.filter(AuditLog.id == -1)
        asset_id = match[0]
    if asset_id is not None:
        query = query.filter(AuditLog.asset_id == asset_id)
    if entity_type:
        query = query.filter(AuditLog.entity_type == entity_type)
    if action:
        query = query.filter(AuditLog.action == action)
    if source:
        if source not in AUDIT_SOURCES:
            raise HTTPException(status_code=400, detail="Unknown source")
        query = query.filter(AuditLog.source == source)
    if actor and actor.strip():
        like = f"%{actor.strip()}%"
        query = query.filter(or_(AuditLog.actor_name.ilike(like), AuditLog.actor_email.ilike(like)))
    if q and q.strip():
        like = f"%{q.strip()}%"
        query = query.filter(
            or_(AuditLog.summary.ilike(like), AuditLog.reason.ilike(like), AuditLog.reference_no.ilike(like))
        )
    # Dates are calendar days in IST, the time the screens show.
    if date_from and date_to and date_to < date_from:
        raise HTTPException(status_code=400, detail="'To' date cannot be before the 'From' date")
    if date_from:
        query = query.filter(AuditLog.created_at >= ist_start(date_from))
    if date_to:
        query = query.filter(AuditLog.created_at < ist_start(date_to + timedelta(days=1)))
    return query


def _filters(
    asset_id: int | None = Query(default=None),
    asset_code: str | None = Query(default=None),
    entity_type: str | None = Query(default=None),
    action: str | None = Query(default=None),
    actor: str | None = Query(default=None),
    source: str | None = Query(default=None),
    q: str | None = Query(default=None),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
) -> dict[str, Any]:
    return {
        "asset_id": asset_id,
        "asset_code": asset_code,
        "entity_type": entity_type,
        "action": action,
        "actor": actor,
        "source": source,
        "q": q,
        "date_from": date_from,
        "date_to": date_to,
    }


@router.get("/assets/{asset_id}/history", response_model=AssetAuditHistory)
def asset_audit_history(
    asset_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_read("assets")),
):
    """Audit records for one asset, newest first. Older rows past the cap are omitted, and the response says so."""
    query = db.query(AuditLog).filter(AuditLog.asset_id == asset_id)
    total = query.count()
    rows = query.order_by(AuditLog.created_at.desc(), AuditLog.id.desc()).limit(HISTORY_LIMIT).all()
    codes = asset_codes(db, rows)
    return AssetAuditHistory(
        items=[audit_out(r, codes) for r in rows],
        total=total,
        limit=HISTORY_LIMIT,
        truncated=total > HISTORY_LIMIT,
    )


@router.get("/audit-logs", response_model=AuditPage)
def list_audit_logs(
    filters: dict[str, Any] = Depends(_filters),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    _: User = Depends(require_read("audit")),
):
    query = _filtered(db, **filters)
    total = query.count()
    rows = query.order_by(AuditLog.created_at.desc(), AuditLog.id.desc()).offset(offset).limit(limit).all()
    codes = asset_codes(db, rows)
    return AuditPage(items=[audit_out(r, codes) for r in rows], total=total, limit=limit, offset=offset)


@router.get("/audit-logs/facets", response_model=AuditFacets)
def audit_facets(db: Session = Depends(get_db), _: User = Depends(require_read("audit"))):
    actions = [r[0] for r in db.query(AuditLog.action).distinct().order_by(AuditLog.action).all()]
    entities = [r[0] for r in db.query(AuditLog.entity_type).distinct().order_by(AuditLog.entity_type).all()]
    return AuditFacets(actions=actions, entity_types=entities, sources=list(AUDIT_SOURCES))


def change_text(changes: list[dict[str, Any]] | None) -> str:
    lines = []
    for c in changes or []:
        old = "—" if c.get("old") in (None, "") else c.get("old")
        new = "—" if c.get("new") in (None, "") else c.get("new")
        lines.append(f"{c.get('entity')}.{c.get('field')}: {old} → {new}")
    return "\n".join(lines)


@router.get("/audit-logs/export")
def export_audit_logs(
    filters: dict[str, Any] = Depends(_filters),
    db: Session = Depends(get_db),
    _: User = Depends(require_read("audit")),
):
    query = _filtered(db, **filters)
    total = query.count()
    rows = query.order_by(AuditLog.created_at.desc(), AuditLog.id.desc()).limit(EXPORT_LIMIT).all()
    codes = asset_codes(db, rows)
    headers = [
        "Time (IST)",
        "Action",
        "Record",
        "Record ID",
        "Asset code",
        "Summary",
        "Changes",
        "Reason",
        "By",
        "By email",
        "Source",
        "Reference",
    ]
    data = [
        [
            format_ist(r.created_at),
            r.action,
            r.entity_type,
            r.entity_id if r.entity_id is not None else "",
            codes.get(r.asset_id, "") if r.asset_id else "",
            r.summary or "",
            change_text(redact_changes(r.changes)),
            r.reason or "",
            r.actor_name or "",
            r.actor_email or "",
            r.source,
            r.reference_no or "",
        ]
        for r in rows
    ]
    if total > EXPORT_LIMIT:
        omitted = total - EXPORT_LIMIT
        data.append(
            [
                "",
                "",
                "",
                "",
                "",
                (
                    f"This export contains the {EXPORT_LIMIT:,} newest matching records. "
                    f"{omitted:,} older matching records were not included."
                ),
                "",
                "",
                "",
                "",
                "",
                "",
            ]
        )
    stamp = datetime.now(IST).strftime("%Y-%m-%d")
    return _xlsx_response(f"audit-log-{stamp}.xlsx", "Audit log", headers, data)
