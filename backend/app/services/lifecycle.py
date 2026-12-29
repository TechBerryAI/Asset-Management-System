from datetime import date

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.asset import Asset, AssetAssignment, AssetRepair, AssetReturn
from app.models.employee import Employee
from app.models.user import User
from app.schemas.asset import (
    AssignRequest,
    DumpRequest,
    FoundRequest,
    LostRequest,
    ReassignRequest,
    RepairCancel,
    RepairComplete,
    RepairCreate,
    RepairUpdate,
    ReturnRequest,
    UpdateMembersRequest,
)
from app.services.assignment_support import (
    assignment_source_label,
    attach_members,
    departments_match,
    normalize_department,
    validate_team_members,
)
from app.services.accessories import (
    CHECKLIST_REQUIRED,
    AccessoryError,
    accessory_labels,
    compare_accessories,
    issued_names,
    normalize_accessories,
)
from app.services.codes import next_assignment_code
from app.services.history import append_history
from app.services.inspections import link_inspection, require_inspection
from app.services.locations import apply_holder_location
from app.services.repairs import (
    CANCELLED_REPAIR_STATUS as REPAIR_CANCELLED,
    COMPLETED_REPAIR_STATUS as REPAIR_COMPLETED,
    IN_PROGRESS_REPAIR_STATUS as REPAIR_IN_PROGRESS,
)


def _get_asset(db: Session, asset_id: int) -> Asset:
    """Load the asset and lock its row until this action commits.

    Two people acting on the same asset at once (one dumps it while another assigns
    it) then run one after the other: the second sees the first one's result and
    its checks reject anything that no longer applies.
    """
    asset = db.query(Asset).filter(Asset.id == asset_id).with_for_update().first()
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found")
    return asset


def _current_assignment(db: Session, asset_id: int) -> AssetAssignment | None:
    return (
        db.query(AssetAssignment)
        .filter(AssetAssignment.asset_id == asset_id, AssetAssignment.returned_date.is_(None))
        .first()
    )


def _open_repair(db: Session, asset_id: int) -> AssetRepair | None:
    return (
        db.query(AssetRepair)
        .filter(AssetRepair.asset_id == asset_id, AssetRepair.status == REPAIR_IN_PROGRESS)
        .first()
    )


def _reject_while_under_repair(db: Session, asset: Asset, action: str) -> None:
    """An asset with an open repair ticket must leave repair before anything else happens."""
    if asset.status == "UNDER_REPAIR" or _open_repair(db, asset.id):
        raise HTTPException(
            status_code=400,
            detail=f"Asset is under repair. Complete or cancel the open repair before {action}.",
        )


def _reject_before(value: date, earliest: date | None, label: str, earliest_label: str) -> None:
    if earliest is not None and value < earliest:
        raise HTTPException(
            status_code=400,
            detail=f"{label} cannot be before the {earliest_label} ({earliest.isoformat()})",
        )


def _checklist(value: dict | None) -> dict[str, bool] | None:
    try:
        return normalize_accessories(value)
    except AccessoryError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _describe_issued(description: str, metadata: dict | None, accessories: dict | None) -> tuple[str, dict | None]:
    if accessories is None:
        return description, metadata
    issued = issued_names(accessories)
    description = f"{description} with {accessory_labels(issued) if issued else 'no accessories'}"
    merged = dict(metadata or {})
    merged["accessories"] = accessories
    return description, merged


def _closure_accessories(
    description: str, metadata: dict, asn: AssetAssignment | None
) -> tuple[str, dict]:
    """Lost and disposal close custody without pretending the items were returned."""
    if asn is None or asn.accessories is None:
        return description, metadata
    issued = issued_names(asn.accessories)
    description += ". Accessories not inspected: " + (accessory_labels(issued) if issued else "none recorded")
    metadata = dict(metadata)
    metadata["issued_accessories"] = asn.accessories
    metadata["accessory_outcome"] = "not_inspected"
    return description, metadata


def _record_return(
    db: Session,
    *,
    asset: Asset,
    asn: AssetAssignment,
    return_date: date,
    performed_by: str,
    condition: str | None = None,
    accessories: dict | None = None,
    remarks: str | None = None,
    note: str | None = None,
) -> tuple[AssetReturn, list[str], list[str]]:
    """Close the assignment with a return record and a RETURNED history entry.

    note is added to the history description only, for returns that another
    action caused (for example a repair that ended without restoring the holder).
    A stored checklist must be answered. An assignment with no checklist is left
    as not recorded, and this function does not invent one.
    """
    accessories = _checklist(accessories)
    if asn.accessories is not None and accessories is None:
        raise HTTPException(status_code=400, detail=CHECKLIST_REQUIRED)
    _reject_before(return_date, asn.assigned_date, "Return date", "assignment date")
    employee = db.query(Employee).filter(Employee.id == asn.employee_id).first() if asn.employee_id else None
    asn.returned_date = return_date
    missing, unexpected = compare_accessories(asn.accessories, accessories)

    if asn.assignment_kind == "team" and asn.team_department:
        description = f"Returned by team {asn.team_department}"
        metadata: dict | None = {"team_department": asn.team_department}
    else:
        description = f"Returned by {employee.name if employee else 'employee'}"
        metadata = {}
    if accessories is not None:
        metadata = {**(metadata or {}), "accessories": accessories}
    if asn.accessories is not None:
        metadata = {**(metadata or {}), "issued_accessories": asn.accessories}
    if missing:
        description += ". Missing: " + accessory_labels(missing)
        metadata = {**(metadata or {}), "missing_accessories": missing}
    if unexpected:
        description += ". Unexpected: " + accessory_labels(unexpected)
        metadata = {**(metadata or {}), "unexpected_accessories": unexpected}
    if note:
        description += f". {note}"

    ret = AssetReturn(
        asset_id=asset.id,
        employee_id=asn.employee_id,
        assignment_id=asn.id,
        return_date=return_date,
        condition=condition,
        accessories=accessories,
        remarks=remarks,
    )
    db.add(ret)
    append_history(
        db,
        asset_id=asset.id,
        action="RETURNED",
        description=description,
        performed_by=performed_by,
        from_employee_id=asn.employee_id,
        event_date=return_date,
        metadata=metadata or None,
    )
    return ret, missing, unexpected


def _employee_target(db: Session, employee_id: int | None) -> Employee:
    if not employee_id:
        raise HTTPException(status_code=400, detail="employee_id is required")
    employee = db.query(Employee).filter(Employee.id == employee_id).with_for_update().one_or_none()
    if not employee or employee.removed_at is not None:
        raise HTTPException(status_code=404, detail="Employee not found")
    if employee.status != "Active":
        raise HTTPException(status_code=400, detail="Employee is not active")
    return employee


def _build_assignment(
    db: Session,
    *,
    asset: Asset,
    kind: str,
    employee_id: int | None,
    team_department: str | None,
    member_ids: list[int],
    assigned_date: date,
    performed_by: str,
    condition: str | None,
    remarks: str | None,
    accessories: dict | None = None,
) -> tuple[AssetAssignment, str, dict | None, int | None]:
    if kind == "team":
        members = validate_team_members(db, team_department or "", member_ids)
        asn = AssetAssignment(
            assignment_code=next_assignment_code(db),
            asset_id=asset.id,
            assignment_kind="team",
            employee_id=None,
            team_department=normalize_department(members[0].department),
            assigned_date=assigned_date,
            assigned_by=performed_by,
            condition=condition,
            remarks=remarks,
            accessories=accessories,
        )
        attach_members(db, asn, members)
        apply_holder_location(asset, members)
        description = f"Assigned to team {asn.team_department} ({len(members)} members)"
        metadata = {"team_department": asn.team_department, "member_ids": [m.id for m in members]}
        return asn, description, metadata, None

    employee = _employee_target(db, employee_id)
    asn = AssetAssignment(
        assignment_code=next_assignment_code(db),
        asset_id=asset.id,
        assignment_kind="employee",
        employee_id=employee.id,
        team_department=None,
        assigned_date=assigned_date,
        assigned_by=performed_by,
        condition=condition,
        remarks=remarks,
        accessories=accessories,
    )
    apply_holder_location(asset, [employee])
    description = f"Assigned to {employee.name} ({employee.employee_code})"
    return asn, description, None, employee.id


def assign_asset(db: Session, body: AssignRequest, performed_by: str, actor: User | None = None) -> AssetAssignment:
    asset = _get_asset(db, body.asset_id)
    if asset.status == "DUMPED":
        raise HTTPException(status_code=400, detail="Cannot assign a dumped asset")
    if asset.status != "AVAILABLE":
        raise HTTPException(status_code=400, detail=f"Asset must be AVAILABLE (current: {asset.status})")
    if _current_assignment(db, asset.id):
        raise HTTPException(status_code=400, detail="Asset already has an active assignment")
    _reject_while_under_repair(db, asset, "assigning it")
    last_returned = (
        db.query(func.max(AssetAssignment.returned_date))
        .filter(AssetAssignment.asset_id == asset.id)
        .scalar()
    )
    _reject_before(body.assigned_date, last_returned, "Assigned date", "previous return date")
    issue_check = require_inspection(
        db, asset=asset, stage="ISSUE", inspection_id=body.inspection_id, actor=actor,
        override_reason=body.photo_override_reason,
    )

    asn, description, metadata, to_employee_id = _build_assignment(
        db,
        asset=asset,
        kind=body.kind,
        employee_id=body.employee_id,
        team_department=body.team_department,
        member_ids=body.member_ids,
        assigned_date=body.assigned_date,
        performed_by=performed_by,
        # No condition given: the asset is handed over as it is, and that is what is recorded.
        condition=body.condition or asset.condition,
        remarks=body.remarks,
        accessories=_checklist(body.accessories),
    )
    description, metadata = _describe_issued(description, metadata, asn.accessories)
    asset.status = "ASSIGNED"
    if body.condition:
        asset.condition = body.condition
    db.add(asn)
    if issue_check.active:
        db.flush()
        link_inspection(db, issue_check, "assignment", asn.id)
    append_history(
        db,
        asset_id=asset.id,
        action="ASSIGNED",
        description=description,
        performed_by=performed_by,
        to_employee_id=to_employee_id,
        event_date=body.assigned_date,
        metadata=metadata,
    )
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=400,
            detail="Could not create this assignment. Please try again.",
        ) from exc
    db.refresh(asn)
    return asn


def return_asset(db: Session, body: ReturnRequest, performed_by: str, actor: User | None = None) -> AssetReturn:
    asset = _get_asset(db, body.asset_id)
    if asset.status == "DUMPED":
        raise HTTPException(status_code=400, detail="Cannot return a dumped asset")
    _reject_while_under_repair(db, asset, "returning it")
    asn = _current_assignment(db, asset.id)
    if not asn:
        raise HTTPException(status_code=400, detail="No active assignment to return")
    check = require_inspection(
        db, asset=asset, stage="RETURN", inspection_id=body.inspection_id, since=asn.assigned_date,
        actor=actor, override_reason=body.photo_override_reason,
    )

    ret, missing, unexpected = _record_return(
        db,
        asset=asset,
        asn=asn,
        return_date=body.return_date,
        performed_by=performed_by,
        condition=body.condition or asset.condition,
        accessories=body.accessories,
        remarks=body.remarks,
    )
    asset.status = "AVAILABLE"
    if body.condition:
        asset.condition = body.condition
    if check.active:
        db.flush()
        link_inspection(db, check, "return", ret.id)
    db.commit()
    db.refresh(ret)
    ret.missing_accessories = missing
    ret.unexpected_accessories = unexpected
    return ret


def reassign_asset(db: Session, body: ReassignRequest, performed_by: str) -> AssetAssignment:
    asset = _get_asset(db, body.asset_id)
    if asset.status != "ASSIGNED":
        raise HTTPException(status_code=400, detail="Asset must be ASSIGNED to reassign")
    asn = _current_assignment(db, asset.id)
    if not asn:
        raise HTTPException(status_code=400, detail="No active assignment found")
    _reject_before(body.reassignment_date, asn.assigned_date, "Reassignment date", "current assignment date")

    if body.kind == "employee":
        if body.new_employee_id == asn.employee_id and asn.assignment_kind == "employee":
            raise HTTPException(status_code=400, detail="New employee is the same as current")
    else:
        current_ids = sorted(m.employee_id for m in asn.members)
        next_ids = sorted(set(body.member_ids))
        if (
            asn.assignment_kind == "team"
            and departments_match(asn.team_department, body.team_department)
            and current_ids == next_ids
        ):
            raise HTTPException(status_code=400, detail="Asset is already assigned to this team")

    old_label = assignment_source_label(asn)
    asn.returned_date = body.reassignment_date
    new_asn, assigned_description, metadata, to_employee_id = _build_assignment(
        db,
        asset=asset,
        kind=body.kind,
        employee_id=body.new_employee_id,
        team_department=body.team_department,
        member_ids=body.member_ids,
        assigned_date=body.reassignment_date,
        performed_by=performed_by,
        condition=body.condition or asset.condition,
        remarks=body.reason,
        # Reassigning hands the same recorded items on to the new holder.
        accessories=dict(asn.accessories) if asn.accessories is not None else None,
    )
    assigned_description, metadata = _describe_issued(assigned_description, metadata, new_asn.accessories)
    if new_asn.accessories is not None:
        metadata = {**(metadata or {}), "accessory_outcome": "transferred"}
    new_label = assigned_description.replace("Assigned to ", "", 1)
    asset.status = "ASSIGNED"
    if body.condition:
        asset.condition = body.condition
    db.add(new_asn)
    reason_text = (body.reason or "").strip()
    if reason_text:
        metadata = {**(metadata or {}), "reason": reason_text}
    reason = f" Reason: {reason_text}" if reason_text else ""
    append_history(
        db,
        asset_id=asset.id,
        action="REASSIGNED",
        description=f"Reassigned from {old_label} to {new_label}.{reason}",
        performed_by=performed_by,
        from_employee_id=asn.employee_id,
        to_employee_id=to_employee_id,
        event_date=body.reassignment_date,
        metadata=metadata,
    )
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=400,
            detail="Could not create this assignment. Please try again.",
        ) from exc
    db.refresh(new_asn)
    return new_asn


def update_assignment_members(
    db: Session, assignment_id: int, body: UpdateMembersRequest, performed_by: str
) -> AssetAssignment:
    asn = (
        db.query(AssetAssignment)
        .filter(AssetAssignment.id == assignment_id, AssetAssignment.returned_date.is_(None))
        .first()
    )
    if not asn:
        raise HTTPException(status_code=404, detail="Current assignment not found")
    if asn.assignment_kind != "team" or not asn.team_department:
        raise HTTPException(status_code=400, detail="Members can only be changed on a team assignment")

    members = validate_team_members(db, asn.team_department, body.member_ids)
    attach_members(db, asn, members)
    if asn.asset is not None:
        apply_holder_location(asn.asset, members)
    append_history(
        db,
        asset_id=asn.asset_id,
        action="UPDATED",
        description=f"Updated team {asn.team_department} members ({len(members)})",
        performed_by=performed_by,
        metadata={"team_department": asn.team_department, "member_ids": [m.id for m in members]},
    )
    db.commit()
    db.refresh(asn)
    return asn


def start_repair(db: Session, body: RepairCreate, performed_by: str, actor: User | None = None) -> AssetRepair:
    asset = _get_asset(db, body.asset_id)
    if asset.status in ("DUMPED", "UNDER_REPAIR", "LOST"):
        raise HTTPException(status_code=400, detail=f"Cannot send asset for repair (status: {asset.status})")
    if _open_repair(db, asset.id):
        raise HTTPException(status_code=400, detail="This asset already has an open repair")
    asn = _current_assignment(db, asset.id)
    if asn:
        _reject_before(body.repair_date, asn.assigned_date, "Repair date", "current assignment date")

    check = require_inspection(
        db, asset=asset, stage="REPAIR_DISPATCH", inspection_id=body.inspection_id, actor=actor,
        override_reason=body.photo_override_reason,
    )
    previous_status = asset.status
    repair = AssetRepair(
        asset_id=asset.id,
        repair_date=body.repair_date,
        problem=body.problem,
        repair_vendor=(body.repair_vendor or "").strip() or None,
        repair_cost=body.repair_cost,
        status=REPAIR_IN_PROGRESS,
        previous_status=previous_status,
        remarks=(body.remarks or "").strip() or None,
    )
    asset.status = "UNDER_REPAIR"
    db.add(repair)
    if check.active:
        db.flush()
        link_inspection(db, check, "repair", repair.id)
    append_history(
        db,
        asset_id=asset.id,
        action="SENT_FOR_REPAIR",
        description=f"Sent for repair: {body.problem} (was {previous_status})",
        performed_by=performed_by,
        event_date=body.repair_date,
        metadata={"previous_status": previous_status},
    )
    db.commit()
    db.refresh(repair)
    return repair


def persist_repair_edit(db: Session, repair_id: int, body: RepairUpdate, performed_by: str) -> AssetRepair:
    repair = db.query(AssetRepair).filter(AssetRepair.id == repair_id).first()
    if not repair:
        raise HTTPException(status_code=404, detail="Repair not found")

    data = body.model_dump(exclude_unset=True)
    if "problem" in data:
        problem = (data["problem"] or "").strip()
        if not problem:
            raise HTTPException(status_code=400, detail="Problem is required")
        data["problem"] = problem
    for key in ("repair_vendor", "remarks"):
        if key in data and isinstance(data[key], str):
            data[key] = data[key].strip() or None
    if "repair_date" in data:
        if data["repair_date"] is None:
            raise HTTPException(status_code=400, detail="Repair date is required")
        if repair.returned_date and data["repair_date"] > repair.returned_date:
            raise HTTPException(
                status_code=400,
                detail=f"Repair date cannot be after the returned date ({repair.returned_date.isoformat()})",
            )

    changed: list[str] = []
    for key in ("repair_date", "problem", "repair_vendor", "repair_cost", "remarks"):
        if key not in data:
            continue
        value = data[key]
        if getattr(repair, key) != value:
            changed.append(key.replace("_", " "))
        setattr(repair, key, value)

    if changed:
        append_history(
            db,
            asset_id=repair.asset_id,
            action="UPDATED",
            description="Updated repair: " + ", ".join(changed),
            performed_by=performed_by,
        )

    db.commit()
    db.refresh(repair)
    return repair


def _open_repair_for_close(db: Session, repair_id: int, end_date: date, end_label: str) -> tuple[AssetRepair, Asset]:
    """Load an in-progress repair whose asset is still under repair, ready to be closed."""
    repair = db.query(AssetRepair).filter(AssetRepair.id == repair_id).first()
    if not repair:
        raise HTTPException(status_code=404, detail="Repair not found")
    if repair.status == REPAIR_COMPLETED:
        raise HTTPException(status_code=400, detail="Repair already completed")
    if repair.status == REPAIR_CANCELLED:
        raise HTTPException(status_code=400, detail="Repair was cancelled")

    asset = _get_asset(db, repair.asset_id)
    if asset.status != "UNDER_REPAIR":
        raise HTTPException(
            status_code=400,
            detail=f"Asset is not under repair (current: {asset.status}). This repair cannot change it.",
        )
    _reject_before(end_date, repair.repair_date, end_label, "repair date")
    return repair, asset


def _reject_unchecked_return(db: Session, asset: Asset, restore: bool | None, accessories: dict | None) -> None:
    """Refuse to close custody before any status is changed when the checklist was skipped."""
    if restore is not False:
        return
    asn = _current_assignment(db, asset.id)
    if asn is not None and asn.accessories is not None and accessories is None:
        raise HTTPException(status_code=400, detail=CHECKLIST_REQUIRED)


def _release_from_repair(
    db: Session, asset: Asset, end_date: date, restore: bool | None
) -> tuple[str, AssetAssignment | None]:
    """Decide where the asset goes after repair.

    An open assignment means the asset was with someone when it was sent. By default
    it goes back to them. When restore is False the assignment is closed with a
    proper return record. Returns (new status, assignment to close or None).
    """
    asn = _current_assignment(db, asset.id)
    if asn and restore is not False:
        asset.status = "ASSIGNED"
        return "ASSIGNED", None
    if asn:
        _reject_before(end_date, asn.assigned_date, "Return date", "assignment date")
    asset.status = "AVAILABLE"
    return "AVAILABLE", asn


def complete_repair(
    db: Session, repair_id: int, body: RepairComplete, performed_by: str, actor: User | None = None
) -> AssetRepair:
    repair, asset = _open_repair_for_close(db, repair_id, body.returned_date, "Returned date")
    _reject_unchecked_return(db, asset, body.restore_to_employee, body.accessories)
    received_check = require_inspection(
        db, asset=asset, stage="REPAIR_RECEIVED", inspection_id=body.inspection_id, since=repair.repair_date,
        actor=actor, override_reason=body.photo_override_reason,
    )
    link_inspection(db, received_check, "repair_received", repair.id)
    dest, to_close = _release_from_repair(db, asset, body.returned_date, body.restore_to_employee)

    repair.returned_date = body.returned_date
    repair.status = REPAIR_COMPLETED
    if body.repair_cost is not None:
        repair.repair_cost = body.repair_cost
    if body.remarks:
        repair.remarks = body.remarks.strip() or repair.remarks

    append_history(
        db,
        asset_id=asset.id,
        action="RECEIVED_FROM_REPAIR",
        description=f"Received from repair. Status set to {dest}",
        performed_by=performed_by,
        event_date=body.returned_date,
        metadata={"repair_id": repair.id, "previous_status": repair.previous_status},
    )
    if to_close:
        _record_return(
            db,
            asset=asset,
            asn=to_close,
            return_date=body.returned_date,
            performed_by=performed_by,
            accessories=body.accessories,
            remarks="Not restored to holder after repair",
            note="Not restored to holder after repair",
        )
    db.commit()
    db.refresh(repair)
    return repair


def cancel_repair(db: Session, repair_id: int, body: RepairCancel, performed_by: str) -> AssetRepair:
    """Cancel an open repair: the asset leaves repair without the repair counting as done."""
    repair, asset = _open_repair_for_close(db, repair_id, body.cancel_date, "Cancel date")
    _reject_unchecked_return(db, asset, body.restore_to_employee, body.accessories)
    dest, to_close = _release_from_repair(db, asset, body.cancel_date, body.restore_to_employee)

    repair.returned_date = body.cancel_date
    repair.status = REPAIR_CANCELLED
    note = f"Cancelled: {body.reason}"
    repair.remarks = ((repair.remarks + "\n") if repair.remarks else "") + note

    append_history(
        db,
        asset_id=asset.id,
        action="REPAIR_CANCELLED",
        description=f"Repair cancelled. Reason: {body.reason}. Status set to {dest}",
        performed_by=performed_by,
        event_date=body.cancel_date,
        metadata={"repair_id": repair.id, "reason": body.reason, "previous_status": repair.previous_status},
    )
    if to_close:
        _record_return(
            db,
            asset=asset,
            asn=to_close,
            return_date=body.cancel_date,
            performed_by=performed_by,
            accessories=body.accessories,
            remarks="Not restored to holder after cancelled repair",
            note="Not restored to holder after cancelled repair",
        )
    db.commit()
    db.refresh(repair)
    return repair


def dump_asset(db: Session, body: DumpRequest, performed_by: str, actor: User | None = None) -> Asset:
    asset = _get_asset(db, body.asset_id)
    if asset.status == "DUMPED":
        raise HTTPException(status_code=400, detail="Asset is already dumped")
    _reject_while_under_repair(db, asset, "dumping it")
    disposal_check = require_inspection(
        db, asset=asset, stage="DISPOSAL", inspection_id=body.inspection_id, actor=actor,
        override_reason=body.photo_override_reason,
    )
    # Plan item 9: nothing is disposed without an approved disposal request.
    from app.services.approvals import require_disposal_approval

    require_disposal_approval(db, asset, performed_by)
    link_inspection(db, disposal_check, "dump", asset.id)

    asn = _current_assignment(db, asset.id)
    if asn:
        _reject_before(body.dump_date, asn.assigned_date, "Dump date", "current assignment date")
        asn.returned_date = body.dump_date
    elif asset.status == "LOST":
        _reject_before(body.dump_date, asset.lost_at, "Dump date", "lost date")

    was_lost = asset.status == "LOST"
    asset.status = "DUMPED"
    asset.dumped_at = body.dump_date
    asset.dump_reason = body.reason
    # A lost asset can be written off. Lost details exist only while status is LOST.
    asset.lost_at = None
    asset.lost_reason = None
    if body.condition:
        asset.condition = body.condition
    if body.remarks:
        asset.notes = ((asset.notes + "\n") if asset.notes else "") + body.remarks

    description = f"Asset dumped. Reason: {body.reason}" + (f". {body.remarks}" if body.remarks else "")
    metadata = {"reason": body.reason, "condition": body.condition, "was_lost": was_lost}
    description, metadata = _closure_accessories(description, metadata, asn)
    append_history(
        db,
        asset_id=asset.id,
        action="DUMPED",
        description=description,
        performed_by=performed_by,
        from_employee_id=asn.employee_id if asn else None,
        event_date=body.dump_date,
        metadata=metadata,
    )
    db.commit()
    db.refresh(asset)
    return asset


def mark_lost(db: Session, body: LostRequest, performed_by: str) -> Asset:
    asset = _get_asset(db, body.asset_id)
    if asset.status == "LOST":
        raise HTTPException(status_code=400, detail="Asset is already marked lost")
    if asset.status == "DUMPED":
        raise HTTPException(status_code=400, detail="Cannot mark a dumped asset as lost")
    _reject_while_under_repair(db, asset, "marking it lost")

    asn = _current_assignment(db, asset.id)
    if asn:
        if body.lost_date < asn.assigned_date:
            raise HTTPException(
                status_code=400,
                detail="Lost date cannot be before the current assignment date",
            )
        asn.returned_date = body.lost_date

    asset.status = "LOST"
    asset.lost_at = body.lost_date
    asset.lost_reason = body.reason
    if body.remarks:
        asset.notes = ((asset.notes + "\n") if asset.notes else "") + body.remarks

    holder = assignment_source_label(asn) if asn else None
    description = f"Marked lost. Reason: {body.reason}"
    if holder:
        description += f". Last with {holder}"
    if body.remarks:
        description += f". {body.remarks}"
    metadata = {
        "reason": body.reason,
        "assignment_id": asn.id if asn else None,
    }
    description, metadata = _closure_accessories(description, metadata, asn)
    append_history(
        db,
        asset_id=asset.id,
        action="LOST",
        description=description,
        performed_by=performed_by,
        from_employee_id=asn.employee_id if asn else None,
        event_date=body.lost_date,
        metadata=metadata,
    )
    db.commit()
    db.refresh(asset)
    return asset


def mark_found(db: Session, body: FoundRequest, performed_by: str) -> Asset:
    asset = _get_asset(db, body.asset_id)
    if asset.status != "LOST":
        raise HTTPException(status_code=400, detail="Only a lost asset can be marked found")
    if asset.lost_at and body.found_date < asset.lost_at:
        raise HTTPException(status_code=400, detail="Found date cannot be before the lost date")
    reason = (body.reason or body.remarks or "").strip()
    if not reason:
        raise HTTPException(
            status_code=400, detail="A reason is required to mark an asset found (where and how it turned up)."
        )

    lost_at, lost_reason = asset.lost_at, asset.lost_reason
    asset.status = "AVAILABLE"
    asset.lost_at = None
    asset.lost_reason = None
    if body.condition:
        asset.condition = body.condition
    if body.remarks:
        asset.notes = ((asset.notes + "\n") if asset.notes else "") + body.remarks

    description = f"Marked found. Status set to AVAILABLE. Reason: {reason}"
    if body.condition:
        description += f". Condition: {body.condition}"
    if body.remarks:
        description += f". {body.remarks}"
    append_history(
        db,
        asset_id=asset.id,
        action="FOUND",
        description=description,
        performed_by=performed_by,
        event_date=body.found_date,
        metadata={
            "lost_at": lost_at.isoformat() if lost_at else None,
            "lost_reason": lost_reason,
            "condition": body.condition,
            "reason": reason,
        },
    )
    db.commit()
    db.refresh(asset)
    return asset
