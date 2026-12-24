"""User manual PDF: any signed-in user can view or download it; only an Admin can upload."""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, Query, UploadFile
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user, require_admin
from app.models.user import User
from app.services import user_manual

router = APIRouter(prefix="/api/user-manual", tags=["user-manual"])


@router.get("")
@router.get("/", include_in_schema=False)
def read_manual(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    return user_manual.metadata(db, current_user)


@router.get("/file")
def read_manual_file(
    download: bool = Query(default=False),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    row = user_manual.load_pdf(db)
    disposition = "attachment" if download else "inline"
    filename = row.file_name.replace('"', "")
    return Response(
        content=row.file_data,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'{disposition}; filename="{filename}"',
            "Cache-Control": "private, no-store",
            "X-Checksum-SHA256": row.checksum_sha256,
        },
    )


@router.post("", status_code=201)
@router.post("/", status_code=201, include_in_schema=False)
def upload_manual(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    user_manual.save_upload(db, file, current_user)
    db.commit()
    return user_manual.metadata(db, current_user)
