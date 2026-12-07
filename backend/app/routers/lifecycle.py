from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session, joinedload

from app.core.database import get_db
from app.core.deps import require_read, require_write
from app.models.asset import Asset, AssetAssignment, AssetRepair, AssetReturn, AssignmentMember
from app.models.user import User
from app.schemas.asset import (
    AssignRequest,
    AssignmentOut,
    DumpRequest,
    FoundRequest,
    LostRequest,
    ReassignRequest,
    RepairCancel,
    RepairComplete,
    RepairCreate,
    RepairOut,
    RepairUpdate,
    ReturnOut,
    ReturnRequest,
    UpdateMembersRequest,
)
from app.services import lifecycle as lifecycle_service
from app.services.asset_health import sync_asset_health
from app.services.assignment_support import holder_name, member_outs, team_label
from app.services.labels import format_asset_type_name

router = APIRouter(prefix="/api", tags=["lifecycle"])


def _assignment_out(asn: AssetAssignment) -> AssignmentOut:
    return AssignmentOut(
        id=asn.id,
        assignment_code=asn.assignment_code,
        asset_id=asn.asset_id,
        asset_code=asn.asset.asset_code,
        asset_type_name=format_asset_type_name(asn.asset.asset_type.name) if asn.asset.asset_type else None,
        brand=asn.asset.brand,
        model=asn.asset.model,
        assignment_kind=asn.assignment_kind or "employee",
        team_department=asn.team_department,
        employee_id=asn.employee_id,
        employee_code=asn.employee.employee_code if asn.employee else None,
        employee_name=holder_name(asn),
        members=member_outs(asn),
        assigned_date=asn.assigned_date,
        returned_date=asn.returned_date,
        assigned_by=asn.assigned_by,
        condition=asn.condition,
        remarks=asn.remarks,
        accessories=asn.accessories,
        is_current=asn.returned_date is None,
    )


def _assignment_query(db: Session):
    return db.query(AssetAssignment).options(
        joinedload(AssetAssignment.asset).joinedload(Asset.asset_type),
        joinedload(AssetAssignment.employee),
        joinedload(AssetAssignment.members).joinedload(AssignmentMember.employee),
    )


def _return_out(ret: AssetReturn) -> ReturnOut:
    asn = ret.assignment
    team = asn.team_department if asn and asn.assignment_kind == "team" else None
    if ret.employee:
        name = ret.employee.name
    elif team:
        name = team_label(team)
    else:
        name = "Team"
    return ReturnOut(
        id=ret.id,
        asset_id=ret.asset_id,
        asset_code=ret.asset.asset_code,
        employee_id=ret.employee_id,
        employee_name=name,
        team_department=team,
        return_date=ret.return_date,
        condition=ret.condition,
        accessories=ret.accessories,
        missing_accessories=list(getattr(ret, "missing_accessories", []) or []),
        unexpected_accessories=list(getattr(ret, "unexpected_accessories", []) or []),
        remarks=ret.remarks,
    )


@router.get("/assignments", response_model=list[AssignmentOut])
def list_assignments(
    current_only: bool = False,
    db: Session = Depends(get_db),
    _: User = Depends(require_read("assignments")),
):
    query = _assignment_query(db)
    if current_only:
        query = query.filter(AssetAssignment.returned_date.is_(None))
    rows = query.order_by(AssetAssignment.assignment_code.asc(), AssetAssignment.id.asc()).all()
    return [_assignment_out(r) for r in rows]


@router.post("/assignments", response_model=AssignmentOut, status_code=201)
def assign(
    body: AssignRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_write("assignments")),
):
    asn = lifecycle_service.assign_asset(db, body, current_user.full_name, actor=current_user)
    sync_asset_health(db, [body.asset_id], performed_by=current_user.full_name)
    asn = _assignment_query(db).filter(AssetAssignment.id == asn.id).first()
    if not asn:
        raise HTTPException(status_code=500, detail="Assignment was created but could not be loaded.")
    return _assignment_out(asn)


@router.post("/returns", response_model=ReturnOut, status_code=201)
def return_asset(
    body: ReturnRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_write("returns")),
):
    ret = lifecycle_service.return_asset(db, body, current_user.full_name, actor=current_user)
    sync_asset_health(db, [body.asset_id], performed_by=current_user.full_name)
    ret = (
        db.query(AssetReturn)
        .options(
            joinedload(AssetReturn.asset),
            joinedload(AssetReturn.employee),
            joinedload(AssetReturn.assignment),
        )
        .filter(AssetReturn.id == ret.id)
        .first()
    )
    return _return_out(ret)


@router.get("/returns", response_model=list[ReturnOut])
def list_returns(db: Session = Depends(get_db), _: User = Depends(require_read("returns"))):
    rows = (
        db.query(AssetReturn)
        .options(
            joinedload(AssetReturn.asset),
            joinedload(AssetReturn.employee),
            joinedload(AssetReturn.assignment),
        )
        .order_by(AssetReturn.return_date.desc())
        .all()
    )
    return [_return_out(r) for r in rows]


@router.post("/reassign", response_model=AssignmentOut, status_code=201)
def reassign(
    body: ReassignRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_write("assignments")),
):
    asn = lifecycle_service.reassign_asset(db, body, current_user.full_name)
    sync_asset_health(db, [body.asset_id], performed_by=current_user.full_name)
    asn = _assignment_query(db).filter(AssetAssignment.id == asn.id).first()
    return _assignment_out(asn)


@router.patch("/assignments/{assignment_id}/members", response_model=AssignmentOut)
def update_members(
    assignment_id: int,
    body: UpdateMembersRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_write("assignments")),
):
    asn = lifecycle_service.update_assignment_members(db, assignment_id, body, current_user.full_name)
    asn = _assignment_query(db).filter(AssetAssignment.id == asn.id).first()
    return _assignment_out(asn)


def _issued_by_asset(db: Session, asset_ids: list[int]) -> dict[int, dict | None]:
    if not asset_ids:
        return {}
    rows = (
        db.query(AssetAssignment.asset_id, AssetAssignment.accessories)
        .filter(AssetAssignment.asset_id.in_(asset_ids), AssetAssignment.returned_date.is_(None))
        .all()
    )
    return {asset_id: accessories for asset_id, accessories in rows}


def _repair_out(repair: AssetRepair, issued: dict | None = None) -> RepairOut:
    return RepairOut(
        id=repair.id,
        asset_id=repair.asset_id,
        asset_code=repair.asset.asset_code,
        brand=repair.asset.brand,
        model=repair.asset.model,
        repair_date=repair.repair_date,
        problem=repair.problem,
        repair_vendor=repair.repair_vendor,
        repair_cost=repair.repair_cost,
        returned_date=repair.returned_date,
        status=repair.status,
        previous_status=repair.previous_status,
        remarks=repair.remarks,
        issued_accessories=issued,
    )


def _repair_with_asset(db: Session, repair_id: int) -> AssetRepair:
    return (
        db.query(AssetRepair)
        .options(joinedload(AssetRepair.asset))
        .filter(AssetRepair.id == repair_id)
        .first()
    )


def _repair_response(db: Session, repair: AssetRepair) -> RepairOut:
    issued = _issued_by_asset(db, [repair.asset_id]).get(repair.asset_id)
    return _repair_out(repair, issued)


@router.get("/repairs", response_model=list[RepairOut])
def list_repairs(db: Session = Depends(get_db), _: User = Depends(require_read("repairs"))):
    rows = (
        db.query(AssetRepair)
        .options(joinedload(AssetRepair.asset))
        .order_by(AssetRepair.repair_date.desc())
        .all()
    )
    issued = _issued_by_asset(db, [row.asset_id for row in rows])
    return [_repair_out(row, issued.get(row.asset_id)) for row in rows]


@router.post("/repairs", response_model=RepairOut, status_code=201)
def create_repair(
    body: RepairCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_write("repairs")),
):
    repair = lifecycle_service.start_repair(db, body, current_user.full_name, actor=current_user)
    sync_asset_health(db, [body.asset_id], performed_by=current_user.full_name)
    return _repair_response(db, _repair_with_asset(db, repair.id))


@router.put("/repairs/{repair_id}", response_model=RepairOut)
def update_repair(
    repair_id: int,
    body: RepairUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_write("repairs")),
):
    repair = lifecycle_service.persist_repair_edit(db, repair_id, body, current_user.full_name)
    sync_asset_health(db, [repair.asset_id], performed_by=current_user.full_name)
    return _repair_response(db, _repair_with_asset(db, repair.id))


@router.post("/repairs/{repair_id}/complete", response_model=RepairOut)
def complete_repair(
    repair_id: int,
    body: RepairComplete,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_write("repairs")),
):
    repair = lifecycle_service.complete_repair(db, repair_id, body, current_user.full_name, actor=current_user)
    sync_asset_health(db, [repair.asset_id], performed_by=current_user.full_name)
    return _repair_response(db, _repair_with_asset(db, repair.id))


@router.post("/repairs/{repair_id}/cancel", response_model=RepairOut)
def cancel_repair(
    repair_id: int,
    body: RepairCancel,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_write("repairs")),
):
    repair = lifecycle_service.cancel_repair(db, repair_id, body, current_user.full_name)
    sync_asset_health(db, [repair.asset_id], performed_by=current_user.full_name)
    return _repair_response(db, _repair_with_asset(db, repair.id))


@router.post("/dump")
def dump_asset(
    body: DumpRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_write("assets")),
):
    asset = lifecycle_service.dump_asset(db, body, current_user.full_name, actor=current_user)
    result = {"id": asset.id, "asset_code": asset.asset_code, "status": asset.status}
    sync_asset_health(db, [body.asset_id], performed_by=current_user.full_name)
    return result


@router.post("/lost")
def mark_lost(
    body: LostRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_write("assets")),
):
    asset = lifecycle_service.mark_lost(db, body, current_user.full_name)
    result = {"id": asset.id, "asset_code": asset.asset_code, "status": asset.status}
    sync_asset_health(db, [body.asset_id], performed_by=current_user.full_name)
    return result


@router.post("/found")
def mark_found(
    body: FoundRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_write("assets")),
):
    asset = lifecycle_service.mark_found(db, body, current_user.full_name)
    result = {"id": asset.id, "asset_code": asset.asset_code, "status": asset.status}
    sync_asset_health(db, [body.asset_id], performed_by=current_user.full_name)
    return result
