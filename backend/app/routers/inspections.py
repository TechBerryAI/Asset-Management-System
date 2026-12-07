"""Condition checks with photos, the shared file download, and the check rules."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy.orm import Session, joinedload

from app.core.access import (
    FORBIDDEN_PHOTO_RULES,
    FORBIDDEN_READ,
    FORBIDDEN_WRITE,
    can_manage_photo_rules,
    can_read,
    can_write,
    is_admin,
    is_it_admin,
)
from app.core.database import get_db
from app.core.deps import get_current_user, require_it_admin
from app.models.asset import Asset
from app.models.files import AssetInspection, StoredFile
from app.models.user import User
from app.services import file_store
from app.services import inspections as svc

router = APIRouter(prefix="/api", tags=["inspections"])

INSPECTORS = ("returns", "repairs", "assets", "assignments")


# Photo evidence is for the IT Admin department only. That is read from the saved account, then the
# usual module access is still needed, so nothing else about permissions is loosened.
def can_take_check(current_user: User = Depends(require_it_admin)) -> User:
    if any(can_write(current_user, module) for module in INSPECTORS):
        return current_user
    raise HTTPException(status_code=403, detail=FORBIDDEN_WRITE)


def can_view_checks(current_user: User = Depends(require_it_admin)) -> User:
    if can_read(current_user, "assets") or any(can_write(current_user, module) for module in INSPECTORS):
        return current_user
    raise HTTPException(status_code=403, detail=FORBIDDEN_READ)


# The photo rules decide which steps need photographs. The Admin role or the IT Admin department changes
# them, read from the saved, active account; nobody else. That is configuration only: the photo evidence
# itself (upload, view, verify, override, finishing a photo step) stays IT Admin only.
def can_change_rules(current_user: User = Depends(get_current_user)) -> User:
    if not can_manage_photo_rules(current_user):
        raise HTTPException(status_code=403, detail=FORBIDDEN_PHOTO_RULES)
    return current_user


class PhotoOut(BaseModel):
    id: int
    label: str | None = None
    file_name: str
    size_bytes: int
    width: int | None = None
    height: int | None = None
    checksum_sha256: str
    uploaded_by: str | None = None
    uploaded_at: datetime


class InspectionOut(BaseModel):
    id: int
    asset_id: int
    asset_code: str | None = None
    stage: str
    stage_label: str
    related_type: str | None = None
    related_id: int | None = None
    checklist: dict[str, str]
    checklist_labels: dict[str, str]
    overall_condition: str
    notes: str | None = None
    employee_id: int | None = None
    employee_name: str | None = None
    photo_count: int
    inspected_by: str | None = None
    inspected_by_email: str | None = None
    inspected_at: datetime
    photos: list[PhotoOut]


class InspectionCompare(BaseModel):
    current: InspectionOut
    previous: InspectionOut | None = None


class StageRule(BaseModel):
    required: bool
    min_photos: int


class InspectionRules(BaseModel):
    applies_to: str
    other_types_min_photos: int
    stages: dict[str, StageRule]


def _out(row: AssetInspection, photos: list[StoredFile]) -> InspectionOut:
    kind = svc.kind_of(row.asset) if row.asset else "default"
    return InspectionOut(
        id=row.id,
        asset_id=row.asset_id,
        asset_code=row.asset.asset_code if row.asset else None,
        stage=row.stage,
        stage_label=svc.STAGE_LABELS.get(row.stage, row.stage),
        related_type=row.related_type,
        related_id=row.related_id,
        checklist=row.checklist or {},
        checklist_labels=dict(svc.CHECKLISTS[kind]),
        overall_condition=row.overall_condition,
        notes=row.notes,
        employee_id=row.employee_id,
        employee_name=row.employee.name if row.employee else None,
        photo_count=row.photo_count,
        inspected_by=row.inspected_by,
        inspected_by_email=row.inspected_by_email,
        inspected_at=row.inspected_at,
        photos=[
            PhotoOut(
                id=p.id,
                label=p.label,
                file_name=p.file_name,
                size_bytes=p.size_bytes,
                width=p.width,
                height=p.height,
                checksum_sha256=p.checksum_sha256,
                uploaded_by=p.uploaded_by,
                uploaded_at=p.uploaded_at,
            )
            for p in photos
        ],
    )


def _with_asset(db: Session):
    return db.query(AssetInspection).options(
        joinedload(AssetInspection.asset).joinedload(Asset.asset_type),
        joinedload(AssetInspection.employee),
    )


@router.get("/inspections/template")
def inspection_template(
    asset_id: int,
    stage: str,
    db: Session = Depends(get_db),
    _: User = Depends(can_take_check),
) -> dict[str, Any]:
    asset = db.query(Asset).options(joinedload(Asset.asset_type)).filter(Asset.id == asset_id).first()
    if asset is None:
        raise HTTPException(status_code=404, detail="Asset not found")
    if stage not in svc.STAGE_LABELS:
        raise HTTPException(status_code=400, detail="Unknown inspection stage")
    return svc.template(db, asset, stage)


@router.post("/inspections", response_model=InspectionOut, status_code=201)
def create_inspection(
    asset_id: int = Form(...),
    stage: str = Form(...),
    overall_condition: str = Form(...),
    checklist: str = Form("{}"),
    notes: str | None = Form(None),
    employee_id: int | None = Form(None),
    photo_labels: list[str] = Form(default=[]),
    photos: list[UploadFile] = File(default=[]),
    db: Session = Depends(get_db),
    current_user: User = Depends(can_take_check),
):
    row = svc.record_inspection(
        db,
        asset_id=asset_id,
        stage=stage,
        overall_condition=overall_condition,
        checklist=checklist,
        notes=notes,
        employee_id=employee_id,
        photos=photos,
        labels=photo_labels,
        actor_name=current_user.full_name,
        actor_email=current_user.email,
    )
    row = _with_asset(db).filter(AssetInspection.id == row.id).one()
    return _out(row, svc.photos_for(db, [row.id]).get(row.id, []))


@router.get("/assets/{asset_id}/inspections", response_model=list[InspectionOut])
def asset_inspections(asset_id: int, db: Session = Depends(get_db), _: User = Depends(can_view_checks)):
    rows = (
        _with_asset(db)
        .filter(AssetInspection.asset_id == asset_id)
        .order_by(AssetInspection.inspected_at.desc(), AssetInspection.id.desc())
        .all()
    )
    photos = svc.photos_for(db, [r.id for r in rows])
    return [_out(r, photos.get(r.id, [])) for r in rows]


@router.get("/inspections/{inspection_id}", response_model=InspectionCompare)
def inspection_with_previous(
    inspection_id: int, db: Session = Depends(get_db), _: User = Depends(can_view_checks)
):
    row = _with_asset(db).filter(AssetInspection.id == inspection_id).first()
    if row is None:
        raise HTTPException(status_code=404, detail="Inspection not found")
    previous = svc.latest_inspection(db, row.asset_id, before_id=row.id)
    if previous is not None:
        previous = _with_asset(db).filter(AssetInspection.id == previous.id).one()
    photos = svc.photos_for(db, [row.id] + ([previous.id] if previous else []))
    return InspectionCompare(
        current=_out(row, photos.get(row.id, [])),
        previous=_out(previous, photos.get(previous.id, [])) if previous else None,
    )


# --------------------------------------------------------------------------- files


def _may_open(user: User, entity_type: str) -> bool:
    if entity_type == "inspection":
        # Condition photos are IT Admin evidence. Not even the Admin role opens them without the department.
        return is_it_admin(user) and (can_read(user, "assets") or any(can_write(user, m) for m in INSPECTORS))
    if is_admin(user):
        return True
    if entity_type == "invoice_import":
        return can_read(user, "invoices")
    if entity_type in ("approval", "quote"):
        return can_read(user, "approvals")
    if entity_type == "ticket":
        return can_read(user, "tickets")
    if entity_type == "email":
        return can_read(user, "repairs") or can_read(user, "vendors")
    return False


def _may_open_file(db: Session, user: User, row) -> bool:
    """A request's supporting documents are as private as the request itself, so they follow its visibility."""
    if row.entity_type == "approval":
        from app.models.approval import ApprovalRequest
        from app.services import approvals

        req = db.get(ApprovalRequest, row.entity_id)
        return req is not None and approvals.can_view(db, user, req, module_read=can_read(user, "approvals"))
    return _may_open(user, row.entity_type)


@router.get("/files/{file_id}")
def download_file(
    file_id: int,
    thumb: bool = Query(default=False),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    row = file_store.load(db, file_id, thumbnail=thumb)
    if not _may_open_file(db, current_user, row):
        raise HTTPException(status_code=403, detail="You do not have access to this file.")
    data = row.thumbnail_data if thumb and row.thumbnail_data else row.file_data
    disposition = "inline" if row.content_type.startswith("image/") or row.content_type == "application/pdf" else "attachment"
    return Response(
        content=data,
        media_type=row.content_type,
        headers={
            "Content-Disposition": f'{disposition}; filename="{row.file_name}"',
            "Cache-Control": "private, max-age=3600",
            "X-Checksum-SHA256": row.checksum_sha256,
        },
    )


@router.get("/files/{file_id}/verify")
def verify_file(file_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    row, ok = file_store.verify(db, file_id)
    if not _may_open_file(db, current_user, row):
        raise HTTPException(status_code=403, detail="You do not have access to this file.")
    return {
        "id": row.id,
        "unchanged": ok,
        "checksum_sha256": row.checksum_sha256,
        "uploaded_by": row.uploaded_by,
        "uploaded_at": row.uploaded_at,
    }


# --------------------------------------------------------------------------- rules


@router.get("/settings/inspection-rules", response_model=InspectionRules)
def read_rules(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    return svc.get_rules(db)


@router.put("/settings/inspection-rules", response_model=InspectionRules)
def write_rules(body: InspectionRules, db: Session = Depends(get_db), current_user: User = Depends(can_change_rules)):
    return svc.save_rules(db, body.model_dump(), current_user.full_name, actor=current_user)
