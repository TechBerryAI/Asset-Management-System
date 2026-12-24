from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import Response
from sqlalchemy import Integer, cast, func, or_
from sqlalchemy.orm import Session, joinedload

from app.core.database import get_db
from app.core.deps import require_read, require_read_or_write, require_write
from app.models.asset import (
    Asset,
    AssetAssignment,
    AssetAttachment,
    AssetHistory,
    AssetSpecification,
    AssetType,
    AssignmentMember,
)
from app.models.employee import Employee
from app.models.user import User
from app.models.vendor import Vendor
from app.schemas.asset import (
    AssetCreate,
    AssetDetail,
    AssetHealthOut,
    AssetListItem,
    AssetSpecOut,
    AssetTypeOut,
    AssetTypeUpdate,
    AssetUpdate,
    ServerRoomUpdate,
    AttachmentOut,
    CurrentAssignmentOut,
    HistoryOut,
    RepairSummaryOut,
)
from app.services.asset_edit import persist_asset_edit
from app.services.asset_health import (
    build_asset_health,
    build_health_map,
    primary_reason,
    sync_asset_health,
)
from app.services.asset_usage import assets_in_use, delete_unused_asset
from app.services.assignment_support import holder_code, holder_name, member_outs
from app.services.attachments import delete_attachment, load_attachment, save_attachment
from app.services.audit_trail import jsonable, log_event
from app.services.employees import canonical_location
from app.services.locations import SERVER_ROOM_LOCATION, sync_asset_to_holder
from app.services.codes import next_asset_code, resolve_or_create_asset_type
from app.services.history import append_history
from app.services.invoice_import import source_invoice
from app.services.labels import format_asset_type_name, is_other_asset_type
from app.services.repairs import summarize_repairs
from app.services.vendors import require_purchasable_vendor
from app.services.warranty import apply_warranty, warranty_days_remaining, warranty_status

router = APIRouter(prefix="/api/assets", tags=["assets"])


HEALTH_FILTERS = frozenset({"HEALTHY", "ATTENTION", "CRITICAL", "OUT_OF_SERVICE"})


def _open_assignments(db: Session, asset_ids: list[int]) -> dict[int, AssetAssignment]:
    """Current assignment of each asset, loaded in one query instead of one per asset."""
    if not asset_ids:
        return {}
    rows = (
        db.query(AssetAssignment)
        .options(joinedload(AssetAssignment.employee))
        .filter(AssetAssignment.asset_id.in_(asset_ids), AssetAssignment.returned_date.is_(None))
        .all()
    )
    return {row.asset_id: row for row in rows}


def _serialize_list_item(
    asset: Asset,
    asn: AssetAssignment | None,
    health: AssetHealthOut | None = None,
    *,
    can_delete: bool = False,
) -> AssetListItem:
    return AssetListItem(
        id=asset.id,
        asset_code=asset.asset_code,
        asset_type_code=asset.asset_type.code,
        asset_type_name=format_asset_type_name(asset.asset_type.name),
        brand=asset.brand,
        model=asset.model,
        serial_number=asset.serial_number,
        vendor_name=asset.vendor.name if asset.vendor else None,
        status=asset.status,
        condition=asset.condition,
        location=asset.location,
        in_server_room=bool(asset.in_server_room),
        server_room_in_use=bool(asset.server_room_in_use),
        purchase_date=asset.purchase_date,
        warranty_expiry_date=asset.warranty_expiry_date,
        warranty_status=warranty_status(asset.warranty_expiry_date),
        current_employee_name=holder_name(asn) if asn else None,
        current_employee_code=holder_code(asn) if asn else None,
        health_status=health.status if health else None,
        health_reason=primary_reason(health) if health else None,
        can_delete=can_delete,
        issued_accessories=asn.accessories if asn else None,
    )


@router.get("/types", response_model=list[AssetTypeOut])
def list_asset_types(db: Session = Depends(get_db), _: User = Depends(require_read("assets"))):
    type_rows = (
        db.query(AssetType, func.count(Asset.id))
        .outerjoin(Asset, Asset.asset_type_id == AssetType.id)
        .filter(AssetType.is_active.is_(True))
        .group_by(AssetType.id)
        .order_by(func.lower(AssetType.name))
        .all()
    )
    formatted = [
        AssetTypeOut(
            id=row.id,
            code=row.code,
            name=format_asset_type_name(row.name),
            useful_life_years=row.useful_life_years,
            track_lifecycle=row.track_lifecycle,
            asset_count=count,
        )
        for row, count in type_rows
    ]
    normal = [t for t in formatted if not is_other_asset_type(code=t.code, name=t.name)]
    other = [t for t in formatted if is_other_asset_type(code=t.code, name=t.name)]
    normal.sort(key=lambda t: t.name.lower())
    return normal + other


@router.delete("/types/{type_id}", status_code=204)
def remove_asset_type(
    type_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_write("assets")),
):
    asset_type = (
        db.query(AssetType)
        .filter(AssetType.id == type_id, AssetType.is_active.is_(True))
        .first()
    )
    if not asset_type:
        raise HTTPException(status_code=404, detail="Asset type not found")
    if is_other_asset_type(code=asset_type.code, name=asset_type.name):
        raise HTTPException(status_code=400, detail="The Other type cannot be removed")
    in_use = db.query(func.count(Asset.id)).filter(Asset.asset_type_id == type_id).scalar() or 0
    if in_use:
        raise HTTPException(
            status_code=400,
            detail=f"Cannot remove this type while {in_use} asset{'s' if in_use != 1 else ''} still use it",
        )
    asset_type.is_active = False
    db.commit()


@router.patch("/types/{type_id}", response_model=AssetTypeOut)
def update_asset_type(
    type_id: int,
    body: AssetTypeUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_write("assets")),
):
    asset_type = (
        db.query(AssetType)
        .filter(AssetType.id == type_id, AssetType.is_active.is_(True))
        .first()
    )
    if not asset_type:
        raise HTTPException(status_code=404, detail="Asset type not found")
    # Partial update: a field that was not sent keeps its stored value.
    sent = body.model_fields_set
    if "useful_life_years" in sent:
        asset_type.useful_life_years = body.useful_life_years
    if "track_lifecycle" in sent:
        asset_type.track_lifecycle = body.track_lifecycle
    db.commit()
    asset_ids = [row[0] for row in db.query(Asset.id).filter(Asset.asset_type_id == type_id).all()]
    sync_asset_health(db, asset_ids, performed_by=current_user.full_name)
    asset_type = db.query(AssetType).filter(AssetType.id == type_id).one()
    return AssetTypeOut(
        id=asset_type.id,
        code=asset_type.code,
        name=format_asset_type_name(asset_type.name),
        useful_life_years=asset_type.useful_life_years,
        track_lifecycle=asset_type.track_lifecycle,
        asset_count=len(asset_ids),
    )


@router.get("", response_model=list[AssetListItem])
def list_assets(
    q: str | None = Query(None),
    status: str | None = None,
    asset_type_id: int | None = None,
    # Laptop and desktop share one number series; this lists both in that order.
    computers: bool = False,
    vendor_id: int | None = None,
    employee_id: int | None = None,
    department: str | None = None,
    location: str | None = None,
    brand: str | None = None,
    purchase_date_from: str | None = None,
    purchase_date_to: str | None = None,
    health: str | None = None,
    # Only assets whose serial number has not been recorded yet (stock-count assets).
    no_serial: bool = False,
    server_room: bool = False,
    db: Session = Depends(get_db),
    _: User = Depends(require_read_or_write("assets", "assignments", "returns", "repairs")),
):
    health_filter = (health or "").strip().upper() or None
    if health_filter and health_filter not in HEALTH_FILTERS:
        raise HTTPException(status_code=400, detail="Invalid health filter")
    query = db.query(Asset).options(
        joinedload(Asset.asset_type),
        joinedload(Asset.vendor),
    )
    if q:
        like = f"%{q}%"
        emp_ids = [
            e.id
            for e in db.query(Employee)
            .filter((Employee.name.ilike(like)) | (Employee.employee_code.ilike(like)))
            .all()
        ]
        asset_ids_from_emp = []
        if emp_ids:
            personal_ids = [
                a.asset_id
                for a in db.query(AssetAssignment)
                .filter(
                    AssetAssignment.employee_id.in_(emp_ids),
                    AssetAssignment.returned_date.is_(None),
                )
                .all()
            ]
            team_ids = [
                a.asset_id
                for a in db.query(AssetAssignment)
                .join(AssignmentMember, AssignmentMember.assignment_id == AssetAssignment.id)
                .filter(
                    AssignmentMember.employee_id.in_(emp_ids),
                    AssetAssignment.returned_date.is_(None),
                )
                .all()
            ]
            asset_ids_from_emp = list({*personal_ids, *team_ids})
        team_asset_ids = [
            a.asset_id
            for a in db.query(AssetAssignment)
            .filter(
                AssetAssignment.returned_date.is_(None),
                AssetAssignment.team_department.ilike(like),
            )
            .all()
        ]
        asset_ids_from_emp = list({*asset_ids_from_emp, *team_asset_ids})
        vendor_ids = [v.id for v in db.query(Vendor).filter(Vendor.name.ilike(like)).all()]
        type_ids = [
            t.id
            for t in db.query(AssetType)
            .filter((AssetType.name.ilike(like)) | (AssetType.code.ilike(like)))
            .all()
        ]
        filters = [
            Asset.asset_code.ilike(like),
            Asset.serial_number.ilike(like),
            Asset.brand.ilike(like),
            Asset.model.ilike(like),
            Asset.status.ilike(like),
            Asset.location.ilike(like),
        ]
        if vendor_ids:
            filters.append(Asset.vendor_id.in_(vendor_ids))
        if type_ids:
            filters.append(Asset.asset_type_id.in_(type_ids))
        if asset_ids_from_emp:
            filters.append(Asset.id.in_(asset_ids_from_emp))

        query = query.filter(or_(*filters))
    if status:
        query = query.filter(Asset.status == status)
    if computers:
        computer_type_ids = [
            row[0]
            for row in db.query(AssetType.id).filter(AssetType.code.in_(("LAPTOP", "DESKTOP"))).all()
        ]
        query = query.filter(Asset.asset_type_id.in_(computer_type_ids or [-1]))
    elif asset_type_id:
        query = query.filter(Asset.asset_type_id == asset_type_id)
    if vendor_id:
        query = query.filter(Asset.vendor_id == vendor_id)
    if location:
        query = query.filter(Asset.location.ilike(f"%{location}%"))
    if brand:
        query = query.filter(Asset.brand.ilike(f"%{brand}%"))
    if no_serial:
        query = query.filter(Asset.serial_number.is_(None))
    if server_room:
        query = query.filter(Asset.in_server_room.is_(True))
    if purchase_date_from:
        query = query.filter(Asset.purchase_date >= purchase_date_from)
    if purchase_date_to:
        query = query.filter(Asset.purchase_date <= purchase_date_to)
    if employee_id or department:
        asn_q = db.query(AssetAssignment.asset_id).filter(AssetAssignment.returned_date.is_(None))
        if employee_id:
            member_asn_ids = db.query(AssignmentMember.assignment_id).filter(
                AssignmentMember.employee_id == employee_id
            )
            asn_q = asn_q.filter(
                or_(
                    AssetAssignment.employee_id == employee_id,
                    AssetAssignment.id.in_(member_asn_ids),
                )
            )
        if department:
            asn_q = asn_q.outerjoin(Employee, Employee.id == AssetAssignment.employee_id).filter(
                or_(
                    Employee.department == department,
                    AssetAssignment.team_department == department,
                )
            )
        query = query.filter(Asset.id.in_(asn_q))

    if computers:
        trailing_number = cast(func.substring(Asset.asset_code, r"([0-9]+)$"), Integer)
        assets = query.order_by(trailing_number, Asset.id).all()
    else:
        assets = query.order_by(Asset.asset_code).all()
    health_map = build_health_map(db, assets)
    if health_filter:
        assets = [a for a in assets if health_map[a.id].status == health_filter]
    current = _open_assignments(db, [a.id for a in assets])
    in_use = assets_in_use(db, assets)
    return [
        _serialize_list_item(a, current.get(a.id), health_map[a.id], can_delete=a.id not in in_use)
        for a in assets
    ]


@router.post("", response_model=AssetDetail, status_code=201)
def create_asset(
    body: AssetCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_write("assets")),
):
    asset_type = db.query(AssetType).filter(AssetType.id == body.asset_type_id).first()
    if not asset_type:
        raise HTTPException(status_code=400, detail="Invalid asset type")

    if is_other_asset_type(code=asset_type.code, name=asset_type.name):
        if not body.custom_asset_type_name or not body.custom_asset_type_name.strip():
            raise HTTPException(status_code=400, detail="Please enter the asset type name")
        try:
            asset_type = resolve_or_create_asset_type(db, body.custom_asset_type_name)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    if db.query(Asset).filter(Asset.serial_number == body.serial_number).first():
        raise HTTPException(status_code=400, detail="Serial number already exists")
    vendor = require_purchasable_vendor(db, body.vendor_id)

    code = next_asset_code(db, asset_type)
    asset = Asset(
        asset_code=code,
        asset_type_id=asset_type.id,
        vendor_id=body.vendor_id,
        brand=body.brand,
        model=body.model,
        serial_number=body.serial_number,
        purchase_date=body.purchase_date,
        purchase_cost=body.purchase_cost,
        received_date=body.received_date,
        first_active_date=body.first_active_date,
        in_service_date=body.in_service_date,
        manufacturing_date=body.manufacturing_date,
        location=canonical_location(db, body.location),
        status="AVAILABLE",
        condition=body.condition,
        notes=body.notes.strip() if body.notes and body.notes.strip() else None,
        warranty_months=body.warranty_months,
    )
    apply_warranty(asset)
    db.add(asset)
    db.flush()

    if body.specifications:
        spec = AssetSpecification(asset_id=asset.id, **body.specifications.model_dump())
        db.add(spec)

    vendor_name = vendor.name if vendor else ""

    performed_by = current_user.full_name
    append_history(
        db,
        asset_id=asset.id,
        action="PURCHASED",
        description=f"Purchased from {vendor_name or 'vendor'}"
        + (f" on {body.purchase_date}" if body.purchase_date else ""),
        performed_by=performed_by,
    )
    append_history(
        db,
        asset_id=asset.id,
        action="RECEIVED",
        description=f"Received into inventory"
        + (f" on {body.received_date}" if body.received_date else ""),
        performed_by=performed_by,
    )
    append_history(
        db,
        asset_id=asset.id,
        action="ADDED_TO_INVENTORY",
        description="Added to available inventory",
        performed_by=performed_by,
    )
    db.commit()
    asset_id = asset.id
    sync_asset_health(db, [asset_id], performed_by=performed_by)
    return get_asset(asset_id, db, current_user)


@router.post("/server-room", response_model=list[AssetListItem])
def update_server_room(
    body: ServerRoomUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_write("assets")),
):
    ids = list(dict.fromkeys(body.asset_ids))
    if not ids:
        raise HTTPException(status_code=400, detail="Select at least one asset")
    assets = (
        db.query(Asset)
        .options(joinedload(Asset.asset_type), joinedload(Asset.vendor))
        .filter(Asset.id.in_(ids))
        .all()
    )
    found = {asset.id: asset for asset in assets}
    missing = [asset_id for asset_id in ids if asset_id not in found]
    if missing:
        raise HTTPException(status_code=404, detail="Asset not found")

    performed_by = current_user.full_name
    for asset_id in ids:
        asset = found[asset_id]
        if body.assigned:
            if asset.status in {"DUMPED", "LOST"}:
                raise HTTPException(
                    status_code=400,
                    detail=f"{asset.asset_code} cannot be placed in the server room while it is {asset.status.replace('_', ' ').lower()}",
                )
            in_use = True if body.in_use is None else body.in_use
            if asset.in_server_room:
                if body.in_use is None or asset.server_room_in_use == in_use:
                    continue
                asset.server_room_in_use = in_use
                append_history(
                    db,
                    asset_id=asset.id,
                    action="UPDATED",
                    description=f"Server room usage set to {'In use' if in_use else 'Not in use'}",
                    performed_by=performed_by,
                )
                continue
            asset.in_server_room = True
            asset.server_room_in_use = in_use
            asset.location = SERVER_ROOM_LOCATION
            append_history(
                db,
                asset_id=asset.id,
                action="SERVER_ROOM_ASSIGNED",
                description=f"Assigned to the server room as {'In use' if in_use else 'Not in use'}",
                performed_by=performed_by,
            )
        else:
            if not asset.in_server_room:
                continue
            asset.in_server_room = False
            asset.server_room_in_use = False
            if (asset.location or "").strip() == SERVER_ROOM_LOCATION:
                asset.location = None
            sync_asset_to_holder(db, asset)
            append_history(
                db,
                asset_id=asset.id,
                action="SERVER_ROOM_REMOVED",
                description="Returned from the server room",
                performed_by=performed_by,
            )
    db.commit()

    refreshed = (
        db.query(Asset)
        .options(joinedload(Asset.asset_type), joinedload(Asset.vendor))
        .filter(Asset.id.in_(ids))
        .all()
    )
    health_map = build_health_map(db, refreshed)
    current = _open_assignments(db, ids)
    in_use = assets_in_use(db, refreshed)
    by_id = {asset.id: asset for asset in refreshed}
    return [
        _serialize_list_item(
            by_id[asset_id],
            current.get(asset_id),
            health_map[asset_id],
            can_delete=asset_id not in in_use,
        )
        for asset_id in ids
    ]


@router.get("/{asset_id}/health", response_model=AssetHealthOut)
def read_asset_health(
    asset_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_read("assets")),
):
    health = build_asset_health(db, asset_id)
    if health is None:
        raise HTTPException(status_code=404, detail="Asset not found")
    return health


@router.get("/{asset_id}", response_model=AssetDetail)
def get_asset(
    asset_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_read("assets")),
):
    from app.models.asset import AssetHistory

    asset = (
        db.query(Asset)
        .options(
            joinedload(Asset.asset_type),
            joinedload(Asset.vendor),
            joinedload(Asset.specification),
            joinedload(Asset.attachments),
            joinedload(Asset.history).joinedload(AssetHistory.from_employee),
            joinedload(Asset.history).joinedload(AssetHistory.to_employee),
        )
        .filter(Asset.id == asset_id)
        .first()
    )
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found")

    asn = (
        db.query(AssetAssignment)
        .options(
            joinedload(AssetAssignment.employee),
            joinedload(AssetAssignment.members).joinedload(AssignmentMember.employee),
        )
        .filter(AssetAssignment.asset_id == asset.id, AssetAssignment.returned_date.is_(None))
        .first()
    )
    current = None
    if asn:
        current = CurrentAssignmentOut(
            id=asn.id,
            assignment_code=asn.assignment_code,
            assignment_kind=asn.assignment_kind or "employee",
            team_department=asn.team_department,
            employee_id=asn.employee_id,
            employee_code=asn.employee.employee_code if asn.employee else None,
            employee_name=holder_name(asn),
            assigned_date=asn.assigned_date,
            condition=asn.condition,
            remarks=asn.remarks,
            accessories=asn.accessories,
            members=member_outs(asn),
        )

    history = []
    for h in sorted(asset.history, key=lambda x: (x.created_at, x.id)):
        history.append(
            HistoryOut(
                id=h.id,
                action=h.action,
                description=h.description,
                performed_by=h.performed_by,
                performed_by_email=h.actor_email,
                timestamp=h.created_at,
                from_employee_name=h.from_employee.name if h.from_employee else None,
                to_employee_name=h.to_employee.name if h.to_employee else None,
            )
        )

    repair_count, repair_total = summarize_repairs(db, asset.id)

    return AssetDetail(
        id=asset.id,
        asset_code=asset.asset_code,
        asset_type=AssetTypeOut(
            id=asset.asset_type.id,
            code=asset.asset_type.code,
            name=format_asset_type_name(asset.asset_type.name),
            useful_life_years=asset.asset_type.useful_life_years,
            track_lifecycle=asset.asset_type.track_lifecycle,
        ),
        vendor_id=asset.vendor_id,
        vendor_name=asset.vendor.name if asset.vendor else None,
        brand=asset.brand,
        model=asset.model,
        serial_number=asset.serial_number,
        purchase_date=asset.purchase_date,
        purchase_cost=asset.purchase_cost,
        received_date=asset.received_date,
        first_active_date=asset.first_active_date,
        in_service_date=asset.in_service_date,
        manufacturing_date=asset.manufacturing_date,
        location=asset.location,
        in_server_room=bool(asset.in_server_room),
        server_room_in_use=bool(asset.server_room_in_use),
        status=asset.status,
        condition=asset.condition,
        notes=asset.notes,
        warranty_months=asset.warranty_months,
        warranty_expiry_date=asset.warranty_expiry_date,
        warranty_status=warranty_status(asset.warranty_expiry_date),
        warranty_days_remaining=warranty_days_remaining(asset.warranty_expiry_date),
        dumped_at=asset.dumped_at,
        dump_reason=asset.dump_reason,
        lost_at=asset.lost_at,
        lost_reason=asset.lost_reason,
        repair_summary=RepairSummaryOut(count=repair_count, total_cost=repair_total),
        specifications=AssetSpecOut.model_validate(asset.specification) if asset.specification else None,
        current_assignment=current,
        attachments=[AttachmentOut.model_validate(row) for row in asset.attachments],
        source_invoice=source_invoice(db, asset.id),
        history=history,
    )


def _get_asset_or_404(db: Session, asset_id: int) -> Asset:
    asset = db.query(Asset).filter(Asset.id == asset_id).first()
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found")
    return asset


@router.post("/{asset_id}/attachments", response_model=AttachmentOut, status_code=201)
def upload_asset_attachment(
    asset_id: int,
    kind: str = Form(...),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_write("assets")),
):
    asset = _get_asset_or_404(db, asset_id)
    return save_attachment(db, asset, file, kind, current_user.full_name)


@router.get("/{asset_id}/attachments/{attachment_id}")
def download_asset_attachment(
    asset_id: int,
    attachment_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_read("assets")),
):
    attachment = load_attachment(db, asset_id, attachment_id)
    return Response(
        content=attachment.file_data,
        media_type=attachment.content_type,
        headers={
            "Content-Disposition": f'attachment; filename="{attachment.original_filename}"',
        },
    )


@router.delete("/{asset_id}/attachments/{attachment_id}", status_code=204)
def remove_asset_attachment(
    asset_id: int,
    attachment_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_write("assets")),
):
    asset = _get_asset_or_404(db, asset_id)
    attachment = (
        db.query(AssetAttachment)
        .filter(AssetAttachment.id == attachment_id, AssetAttachment.asset_id == asset_id)
        .first()
    )
    if not attachment:
        raise HTTPException(status_code=404, detail="Attachment not found")
    delete_attachment(db, asset, attachment)


@router.put("/{asset_id}", response_model=AssetDetail)
def update_asset(
    asset_id: int,
    body: AssetUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_write("assets")),
):
    persist_asset_edit(db, asset_id, body, current_user.full_name)
    sync_asset_health(db, [asset_id], performed_by=current_user.full_name)
    return get_asset(asset_id, db, current_user)


ASSET_HAS_HISTORY = (
    "This asset has been used or other records refer to it (an assignment, repair, condition check, "
    "invoice, approval request or ticket), so its history is kept. Use Dump to retire it."
)


@router.delete("/{asset_id}", status_code=204)
def delete_asset(
    asset_id: int,
    reason: str | None = Query(default=None, max_length=1000),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_write("assets")),
):
    reason = (reason or "").strip()
    if not reason:
        raise HTTPException(status_code=400, detail="A reason is required to delete an asset.")
    # Locked so the asset cannot be assigned or repaired while it is being deleted.
    asset = db.query(Asset).filter(Asset.id == asset_id).with_for_update().first()
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found")

    # Delete is for a record added by mistake. Once an asset has been used its
    # history is kept: retire it with Dump instead.
    if asset.id in assets_in_use(db, [asset]):
        raise HTTPException(status_code=400, detail=ASSET_HAS_HISTORY)

    # Bulk deletes below skip the session hook, so the child rows are snapshotted first.
    removed: list[dict] = []
    spec = db.query(AssetSpecification).filter(AssetSpecification.asset_id == asset.id).first()
    if spec is not None:
        for key in (
            "processor", "generation", "ram", "ram_type", "storage", "storage_type", "gpu", "gpu_memory",
            "operating_system", "screen_size", "resolution", "panel_type", "ports", "connection_type",
            "storage_capacity", "interface", "cable_type", "length", "connector", "other_details",
        ):
            value = getattr(spec, key)
            if value is not None:
                removed.append({"entity": "specification", "id": spec.id, "field": key, "old": jsonable(value), "new": None})
    for attachment in db.query(AssetAttachment).filter(AssetAttachment.asset_id == asset.id):
        removed.append(
            {
                "entity": "attachment",
                "id": attachment.id,
                "field": "original_filename",
                "old": attachment.original_filename,
                "new": None,
            }
        )
    log_event(
        db,
        "DELETED",
        entity_type="asset",
        entity_id=asset.id,
        asset_id=asset.id,
        summary=f"Deleted {asset.asset_code} ({asset.brand} {asset.model}), added by mistake",
        reason=reason,
        performed_by=current_user.full_name,
        field_changes=removed or None,
    )
    delete_unused_asset(db, asset)
    db.commit()
