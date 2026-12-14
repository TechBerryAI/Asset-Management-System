"""Admin APIs for Windows Agent provisioning and device management."""

from __future__ import annotations

import asyncio
import csv
import io
import json
from datetime import datetime

from fastapi import APIRouter, Depends, Query, Request, status
from fastapi.responses import Response, StreamingResponse
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import SessionLocal, get_db
from app.core.deps import require_admin
from app.models.user import User
from app.schemas.agent import (
    AgentActivityEvent,
    AgentActivityPage,
    AgentDeviceDetail,
    AgentDeviceListItem,
    AgentLocationHistoryPage,
    AgentLocationPoint,
    DeviceAssociateRequest,
    ProvisioningCodeCreate,
    ProvisioningCodeOut,
    ReverseGeocodeOut,
)
from app.services import agent_devices as svc
from app.services import audit
from app.services import geocode as geocode_svc

router = APIRouter(prefix="/api/agent", tags=["agent-admin"])


def _code_out(row, *, plaintext: str | None = None) -> ProvisioningCodeOut:
    asset_code = row.asset.asset_code if getattr(row, "asset", None) is not None else None
    return ProvisioningCodeOut(
        id=row.id,
        public_id=row.public_id,
        asset_id=row.asset_id,
        asset_code=asset_code,
        code=plaintext,
        code_prefix=row.code_prefix,
        expires_at=row.expires_at,
        used_at=row.used_at,
        revoked_at=row.revoked_at,
        created_by_email=row.created_by_email,
        note=row.note,
        created_at=row.created_at,
        status=svc.provisioning_status(row),
    )


def _location_points(rows) -> list[AgentLocationPoint]:
    stale_minutes = get_settings().agent_location_stale_after_minutes
    now = svc.utcnow()
    result: list[AgentLocationPoint] = []
    for row in rows:
        age = now - svc.ensure_aware(row.recorded_at)
        result.append(
            AgentLocationPoint(
                event_id=str(row.event_id),
                latitude=row.latitude,
                longitude=row.longitude,
                accuracy_meters=row.accuracy_meters,
                source=row.source,
                is_approximate=row.is_approximate,
                recorded_at=row.recorded_at,
                received_at=row.received_at,
                is_stale=age.total_seconds() > stale_minutes * 60,
            )
        )
    return result


@router.get("/geocode/reverse", response_model=ReverseGeocodeOut)
def reverse_geocode(
    lat: float = Query(..., ge=-90, le=90),
    lng: float = Query(..., ge=-180, le=180),
    _: User = Depends(require_admin),
):
    """Resolve coordinates to the best available street address for map popups."""
    result = geocode_svc.reverse_geocode(lat, lng)
    return ReverseGeocodeOut(
        lat=result.lat,
        lng=result.lng,
        address=result.address,
        place_name=result.place_name,
        maps_url=result.maps_url,
    )


@router.get("/devices", response_model=list[AgentDeviceListItem])
def list_devices(
    q: str | None = Query(None),
    asset_id: int | None = Query(None),
    employee_id: int | None = Query(None),
    status: str | None = Query(None, description="registered|revoked|disabled|deregistered"),
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    devices = svc.list_devices(
        db, q=q, asset_id=asset_id, employee_id=employee_id, status_filter=status
    )
    return [AgentDeviceListItem(**svc.device_list_payload(db, d)) for d in devices]


@router.get("/devices/{device_id}", response_model=AgentDeviceDetail)
def get_device(
    device_id: str,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    device = svc.get_device_or_404(db, device_id)
    return AgentDeviceDetail(**svc.device_detail_payload(db, device))


@router.get("/devices/{device_id}/location", response_model=AgentLocationPoint | None)
def get_device_location(
    device_id: str,
    record_view: bool = Query(
        False,
        description="When true, record an audit event (never for polling/SSE).",
    ),
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    device = svc.get_device_or_404(db, device_id)
    if record_view:
        svc.record_location_viewed(db, device, admin)
    if device.last_latitude is None or device.last_longitude is None or device.last_location_at is None:
        return None
    return AgentLocationPoint(
        event_id="latest",
        latitude=device.last_latitude,
        longitude=device.last_longitude,
        accuracy_meters=device.last_accuracy_meters,
        source=device.last_location_source or "Unknown",
        is_approximate=bool(device.last_location_approximate),
        recorded_at=device.last_location_at,
        received_at=device.last_location_at,
        is_stale=svc.location_is_stale(device),
    )


@router.get("/devices/{device_id}/location-history", response_model=AgentLocationHistoryPage)
def get_location_history(
    device_id: str,
    date_from: datetime | None = Query(None),
    date_to: datetime | None = Query(None),
    q: str | None = Query(None, description="Search source or event id"),
    limit: int = Query(50, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    record_view: bool = Query(
        False,
        description="When true, record a history-viewed audit (deduped 10 minutes).",
    ),
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    device = svc.get_device_or_404(db, device_id)
    if record_view:
        svc.record_location_history_viewed(
            db,
            device,
            admin,
            details={
                "date_from": str(date_from),
                "date_to": str(date_to),
                "limit": limit,
                "offset": offset,
                "q": q,
            },
        )
    rows, total = svc.location_history(
        db,
        device,
        date_from=date_from,
        date_to=date_to,
        limit=limit,
        offset=offset,
        q=q,
    )
    return AgentLocationHistoryPage(
        items=_location_points(rows),
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/devices/{device_id}/location-history/export")
def export_location_history(
    device_id: str,
    date_from: datetime | None = Query(None),
    date_to: datetime | None = Query(None),
    q: str | None = Query(None),
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    device = svc.get_device_or_404(db, device_id)
    audit.record_event(
        db,
        svc.AGENT_LOCATION_CSV_EXPORTED,
        target=device.server_device_id,
        actor_email=admin.email,
        details={"date_from": str(date_from), "date_to": str(date_to), "q": q},
        commit=True,
    )
    rows = svc.location_history_csv_rows(
        db, device, date_from=date_from, date_to=date_to, q=q
    )
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(
        [
            "recorded_at_utc",
            "received_at_utc",
            "latitude",
            "longitude",
            "accuracy_meters",
            "source",
            "is_approximate",
            "event_id",
        ]
    )
    for row in rows:
        writer.writerow(
            [
                svc.ensure_aware(row.recorded_at).isoformat(),
                svc.ensure_aware(row.received_at).isoformat(),
                row.latitude,
                row.longitude,
                row.accuracy_meters if row.accuracy_meters is not None else "",
                row.source,
                "yes" if row.is_approximate else "no",
                str(row.event_id),
            ]
        )
    payload = buffer.getvalue()
    filename = f"agent-location-{device.server_device_id[:8]}.csv"
    return StreamingResponse(
        iter([payload]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/devices/{device_id}/activity", response_model=AgentActivityPage)
def get_device_activity(
    device_id: str,
    limit: int = Query(15, ge=1, le=100),
    offset: int = Query(0, ge=0),
    q: str | None = Query(None, description="Search action or actor email"),
    category: str | None = Query(
        None,
        description="registration|credential|admin|assignment|location|information",
    ),
    date_from: datetime | None = Query(None),
    date_to: datetime | None = Query(None),
    meaningful_only: bool = Query(
        False,
        description="When true, return only lifecycle events (enrol, disable, consent-like admin actions).",
    ),
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    device = svc.get_device_or_404(db, device_id)
    items, total = svc.device_activity(
        db,
        device,
        limit=limit,
        offset=offset,
        q=q,
        category=category,
        date_from=date_from,
        date_to=date_to,
        meaningful_only=meaningful_only,
    )
    return AgentActivityPage(
        items=[AgentActivityEvent(**item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/devices/{device_id}/stream")
async def stream_device(
    device_id: str,
    request: Request,
    _: User = Depends(require_admin),
):
    """SSE stream of device detail snapshots when location/presence changes.

    Does not write audit events. Authenticated via the normal Bearer admin JWT
    (use fetch streaming; EventSource cannot set Authorization).
    """

    async def event_generator():
        last_signature: tuple | None = None
        # Confirm the device exists once before streaming.
        with SessionLocal() as db:
            svc.get_device_or_404(db, device_id)

        while True:
            if await request.is_disconnected():
                break
            with SessionLocal() as db:
                device = svc.get_device_or_404(db, device_id)
                payload = svc.device_detail_payload(db, device)
            signature = (
                payload.get("last_location_at"),
                payload.get("last_seen_at"),
                payload.get("last_heartbeat_at"),
                payload.get("presence"),
                payload.get("location_status"),
                payload.get("last_latitude"),
                payload.get("last_longitude"),
                payload.get("registration_status"),
                payload.get("pending_event_count"),
            )
            if signature != last_signature:
                last_signature = signature
                body = AgentDeviceDetail(**payload).model_dump(mode="json")
                yield f"event: device\ndata: {json.dumps(body, default=str)}\n\n"
            await asyncio.sleep(3)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/devices/{device_id}/associate", response_model=AgentDeviceDetail)
def associate_device(
    device_id: str,
    body: DeviceAssociateRequest,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    device = svc.get_device_or_404(db, device_id)
    device = svc.associate_device(db, device, body, admin)
    return AgentDeviceDetail(**svc.device_detail_payload(db, device))


@router.post("/devices/{device_id}/revoke", response_model=AgentDeviceDetail)
def revoke_device(
    device_id: str,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    device = svc.get_device_or_404(db, device_id)
    device = svc.revoke_device(db, device, admin)
    return AgentDeviceDetail(**svc.device_detail_payload(db, device))


@router.post("/devices/{device_id}/disable", response_model=AgentDeviceDetail)
def disable_device(
    device_id: str,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    device = svc.get_device_or_404(db, device_id)
    device = svc.disable_device(db, device, admin)
    return AgentDeviceDetail(**svc.device_detail_payload(db, device))


@router.post("/devices/{device_id}/enable", response_model=AgentDeviceDetail)
def enable_device(
    device_id: str,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    device = svc.get_device_or_404(db, device_id)
    device = svc.enable_device(db, device, admin)
    return AgentDeviceDetail(**svc.device_detail_payload(db, device))


@router.post("/devices/{device_id}/deregister", response_model=AgentDeviceDetail)
def deregister_device(
    device_id: str,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    device = svc.get_device_or_404(db, device_id)
    device = svc.deregister_device(db, device, admin)
    return AgentDeviceDetail(**svc.device_detail_payload(db, device))


@router.delete("/devices/{device_id}", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
def delete_device(
    device_id: str,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """Permanently delete the agent device record (locations/events cascade)."""
    device = svc.get_device_or_404(db, device_id)
    svc.delete_device(db, device, admin)


@router.get("/provisioning-codes", response_model=list[ProvisioningCodeOut])
def list_codes(
    asset_id: int | None = Query(None),
    include_used: bool = Query(True),
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    rows = svc.list_provisioning_codes(db, asset_id=asset_id, include_used=include_used)
    return [_code_out(row) for row in rows]


@router.post("/provisioning-codes", response_model=ProvisioningCodeOut, status_code=201)
def create_code(
    body: ProvisioningCodeCreate,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    row, plaintext = svc.create_provisioning_code(db, body, admin)
    # Reload with asset for asset_code.
    rows = svc.list_provisioning_codes(db, asset_id=row.asset_id)
    matched = next((r for r in rows if r.id == row.id), row)
    return _code_out(matched, plaintext=plaintext)


@router.delete("/provisioning-codes/{code_id}", response_model=ProvisioningCodeOut)
def delete_code(
    code_id: str,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    row = svc.revoke_provisioning_code(db, code_id, admin)
    return _code_out(row)
