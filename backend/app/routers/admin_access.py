"""Admin and USB access: only an Admin can see who is approved, view the proof, or replace it."""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, Query, UploadFile
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import require_admin
from app.models.user import User
from app.services import admin_access

router = APIRouter(prefix="/api/admin-access", tags=["admin-access"])


@router.get("")
@router.get("/", include_in_schema=False)
def read_admin_access(db: Session = Depends(get_db), current_user: User = Depends(require_admin)):
    return admin_access.metadata(db, current_user)


@router.get("/file")
def read_admin_access_file(
    download: bool = Query(default=False),
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    row = admin_access.load_proof(db)
    disposition = "attachment" if download else "inline"
    filename = row.file_name.replace('"', "")
    return Response(
        content=row.file_data,
        media_type=row.content_type or "application/octet-stream",
        headers={
            "Content-Disposition": f'{disposition}; filename="{filename}"',
            "Cache-Control": "private, no-store",
            "X-Checksum-SHA256": row.checksum_sha256,
        },
    )


@router.post("", status_code=201)
@router.post("/", status_code=201, include_in_schema=False)
def upload_admin_access_proof(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    admin_access.save_upload(db, file, current_user)
    db.commit()
    return admin_access.metadata(db, current_user)
