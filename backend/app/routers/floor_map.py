"""Floor map and server room PDFs: any signed-in user can view or download; only an Admin can upload."""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, Query, UploadFile
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user, require_admin
from app.models.user import User
from app.services import floor_map

router = APIRouter(prefix="/api/floor-map", tags=["floor-map"])


def _pdf_response(row, download: bool) -> Response:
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


@router.get("")
@router.get("/", include_in_schema=False)
def read_map(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    return floor_map.metadata(db, current_user)


@router.get("/file")
def read_map_file(
    download: bool = Query(default=False),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    return _pdf_response(floor_map.load_pdf(db), download)


@router.post("", status_code=201)
@router.post("/", status_code=201, include_in_schema=False)
def upload_map(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    floor_map.save_upload(db, file, current_user)
    db.commit()
    return floor_map.metadata(db, current_user)


@router.get("/server-room")
def read_server_room(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    return floor_map.metadata(db, current_user, "server_room")


@router.get("/server-room/file")
def read_server_room_file(
    download: bool = Query(default=False),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    return _pdf_response(floor_map.load_pdf(db, "server_room"), download)


@router.post("/server-room", status_code=201)
def upload_server_room(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    floor_map.save_upload(db, file, current_user, "server_room")
    db.commit()
    return floor_map.metadata(db, current_user, "server_room")
