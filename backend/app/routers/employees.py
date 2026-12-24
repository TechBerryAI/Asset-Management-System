from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import require_read, require_read_or_write, require_write
from app.core.identity import normalize_email
from app.models.asset import Asset, AssetAssignment, AssetType, AssignmentMember
from app.models.employee import Employee
from app.models.user import User
from app.schemas.employee import (
    EmployeeAssignedAsset,
    EmployeeCreate,
    EmployeeDetail,
    EmployeeListOut,
    EmployeeOut,
    EmployeeUpdate,
)
from app.services.employees import (
    canonical_location,
    canonical_value,
    employee_has_asset_history,
    employee_has_open_assignments,
)
from app.services.locations import clean_location, sync_assets_held_by
from app.services.software_allocations import (
    employee_has_open_software_allocations,
    employee_has_software_records,
)
from app.services.labels import format_asset_type_name
from app.services import audit
router = APIRouter(prefix="/api/employees", tags=["employees"])

EMPLOYEE_HAS_HISTORY = (
    "This employee has asset history, so the record is kept. "
    "Leave them Inactive: they cannot receive assets and their past assignments stay in reports."
)
SOFTWARE_BLOCKS_INACTIVE = "Revoke all software licenses before setting this employee to Inactive."
SOFTWARE_BLOCKS_DELETE = "Revoke all software licenses before deleting this employee."
EMPLOYEE_HAS_SOFTWARE_HISTORY = (
    "This employee has software allocation history or owns a software product, so the record is kept. "
    "Leave them Inactive: their past allocations stay in the software timeline."
)


@router.get("", response_model=list[EmployeeListOut])
def list_employees(
    q: str | None = Query(None),
    status: str | None = None,
    department: str | None = None,
    db: Session = Depends(get_db),
    _: User = Depends(require_read_or_write("employees", "assignments")),
):
    query = db.query(Employee)
    if q:
        like = f"%{q}%"
        query = query.filter(
            (Employee.name.ilike(like))
            | (Employee.employee_code.ilike(like))
            | (Employee.email.ilike(like))
            | (Employee.department.ilike(like))
            | (Employee.designation.ilike(like))
            | (Employee.location.ilike(like))
            | (Employee.status.ilike(like))
            | (Employee.work_device.ilike(like))
        )
    if status:
        query = query.filter(Employee.status == status)
    if department:
        query = query.filter(Employee.department == department)
    employees = query.order_by(Employee.name).all()

    personal_ids = {
        row[0]
        for row in db.query(AssetAssignment.employee_id).filter(
            AssetAssignment.returned_date.is_(None),
            AssetAssignment.employee_id.isnot(None),
        )
    }
    team_ids = {
        row[0]
        for row in db.query(AssignmentMember.employee_id)
        .join(AssetAssignment, AssetAssignment.id == AssignmentMember.assignment_id)
        .filter(
            AssetAssignment.returned_date.is_(None),
            AssetAssignment.assignment_kind == "team",
        )
    }
    assigned_ids = personal_ids | team_ids

    result = []
    for emp in employees:
        row = EmployeeListOut.model_validate(emp)
        row.has_assigned_assets = emp.id in assigned_ids
        result.append(row)
    return result


@router.post("", response_model=EmployeeOut, status_code=201)
def create_employee(
    body: EmployeeCreate,
    db: Session = Depends(get_db),
    _: User = Depends(require_write("employees")),
):
    email = normalize_email(str(body.email))
    if db.query(Employee).filter(func.lower(Employee.email) == email).first():
        raise HTTPException(status_code=400, detail="Email already exists")
    code = body.employee_code.strip()
    if not code:
        raise HTTPException(status_code=400, detail="Employee code is required")
    if db.query(Employee).filter(Employee.employee_code == code).first():
        raise HTTPException(status_code=400, detail="Employee code already exists")
    emp = Employee(
        employee_code=code,
        name=body.name,
        email=email,
        department=canonical_value(db, Employee.department, body.department),
        designation=body.designation,
        location=canonical_location(db, body.location) or "",
        joining_date=body.joining_date,
        status=body.status,
        work_device=body.work_device,
    )
    db.add(emp)
    db.commit()
    db.refresh(emp)
    return emp


@router.get("/{employee_id}", response_model=EmployeeDetail)
def get_employee(
    employee_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_read("employees")),
):
    emp = db.query(Employee).filter(Employee.id == employee_id).first()
    if not emp:
        raise HTTPException(status_code=404, detail="Employee not found")
    personal = (
        db.query(AssetAssignment, Asset, AssetType)
        .join(Asset, Asset.id == AssetAssignment.asset_id)
        .join(AssetType, AssetType.id == Asset.asset_type_id)
        .filter(AssetAssignment.employee_id == employee_id, AssetAssignment.returned_date.is_(None))
        .all()
    )
    team_rows = (
        db.query(AssetAssignment, Asset, AssetType)
        .join(Asset, Asset.id == AssetAssignment.asset_id)
        .join(AssetType, AssetType.id == Asset.asset_type_id)
        .join(AssignmentMember, AssignmentMember.assignment_id == AssetAssignment.id)
        .filter(
            AssignmentMember.employee_id == employee_id,
            AssetAssignment.returned_date.is_(None),
            AssetAssignment.assignment_kind == "team",
        )
        .all()
    )
    seen: set[int] = set()
    assigned = []
    for asn, asset, atype in personal + team_rows:
        if asset.id in seen:
            continue
        seen.add(asset.id)
        assigned.append(
            EmployeeAssignedAsset(
                asset_id=asset.id,
                asset_code=asset.asset_code,
                asset_type_name=format_asset_type_name(atype.name),
                brand=asset.brand,
                model=asset.model,
                assigned_date=asn.assigned_date,
                status=asset.status,
                team_department=asn.team_department if asn.assignment_kind == "team" else None,
            )
        )
    return EmployeeDetail(
        id=emp.id,
        employee_code=emp.employee_code,
        name=emp.name,
        email=emp.email,
        department=emp.department,
        designation=emp.designation,
        location=emp.location,
        joining_date=emp.joining_date,
        status=emp.status,
        work_device=emp.work_device,
        created_at=emp.created_at,
        assigned_assets=assigned,
    )


@router.put("/{employee_id}", response_model=EmployeeOut)
def update_employee(
    employee_id: int,
    body: EmployeeUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_write("employees")),
):
    emp = db.query(Employee).filter(Employee.id == employee_id).with_for_update().first()
    if not emp:
        raise HTTPException(status_code=404, detail="Employee not found")
    data = body.model_dump(exclude_unset=True)
    if "employee_code" in data:
        code = (data["employee_code"] or "").strip()
        if not code:
            raise HTTPException(status_code=400, detail="Employee code is required")
        exists = (
            db.query(Employee)
            .filter(Employee.employee_code == code, Employee.id != employee_id)
            .first()
        )
        if exists:
            raise HTTPException(status_code=400, detail="Employee code already exists")
        data["employee_code"] = code
    if "email" in data:
        data["email"] = normalize_email(str(data["email"]))
        exists = (
            db.query(Employee)
            .filter(func.lower(Employee.email) == data["email"], Employee.id != employee_id)
            .first()
        )
        if exists:
            raise HTTPException(status_code=400, detail="Email already exists")
    new_status = data.get("status", emp.status)
    becoming_inactive = (new_status or "").strip().lower() == "inactive"
    currently_inactive = (emp.status or "").strip().lower() == "inactive"
    if becoming_inactive and not currently_inactive and employee_has_open_assignments(db, employee_id):
        raise HTTPException(
            status_code=400,
            detail="Return all assigned assets before setting this employee to Inactive.",
        )
    if becoming_inactive and not currently_inactive and employee_has_open_software_allocations(db, employee_id):
        raise HTTPException(
            status_code=400,
            detail=SOFTWARE_BLOCKS_INACTIVE,
        )
    if "location" in data:
        data["location"] = (canonical_location(db, data["location"]) or "")[:100]
        if not data["location"]:
            raise HTTPException(status_code=400, detail="Location is required")
    if data.get("department") is not None:
        data["department"] = canonical_value(db, Employee.department, data["department"])
    previous_status = emp.status
    previous_location = clean_location(emp.location)
    for key, value in data.items():
        setattr(emp, key, value)
    if previous_status != emp.status:
        audit.record_event(
            db,
            audit.EMPLOYEE_STATUS_CHANGED,
            target=emp.email,
            actor_email=current_user.email,
            details={"from": previous_status, "to": emp.status, "employee_id": emp.id},
        )
    if "location" in data and clean_location(emp.location) != previous_location:
        sync_assets_held_by(db, emp.id)
    db.commit()
    db.refresh(emp)
    return emp


@router.delete("/{employee_id}", status_code=204)
def delete_employee(
    employee_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_write("employees")),
):
    emp = db.query(Employee).filter(Employee.id == employee_id).first()
    if not emp:
        raise HTTPException(status_code=404, detail="Employee not found")

    if employee_has_open_assignments(db, employee_id):
        raise HTTPException(
            status_code=400,
            detail="Return all assigned assets before deleting this employee.",
        )

    if employee_has_open_software_allocations(db, employee_id):
        raise HTTPException(
            status_code=400,
            detail=SOFTWARE_BLOCKS_DELETE,
        )

    if (emp.status or "").strip().lower() != "inactive":
        raise HTTPException(
            status_code=400,
            detail="Set this employee to Inactive before deleting them.",
        )

    # Custody records and history are never rewritten. An employee who held assets
    # stays as Inactive so reports and timelines keep their name.
    if employee_has_asset_history(db, employee_id):
        raise HTTPException(
            status_code=400,
            detail=EMPLOYEE_HAS_HISTORY,
        )
    if employee_has_software_records(db, employee_id):
        raise HTTPException(
            status_code=400,
            detail=EMPLOYEE_HAS_SOFTWARE_HISTORY,
        )

    db.delete(emp)
    db.commit()
