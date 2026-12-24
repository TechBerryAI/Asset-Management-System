"""The workspace user-manual PDF: one current file that every signed-in user can open."""

from __future__ import annotations

import uuid
from pathlib import Path

from fastapi import HTTPException, UploadFile
from sqlalchemy.orm import Session

from app.models.files import StoredFile
from app.models.user import User
from app.services import file_store
from app.services.app_settings import get_setting, put_setting

SETTING_KEY = "user_manual"
ENTITY_TYPE = "user_manual"
DEFAULT_NAME = "Asset-Management-System-User-Manual.pdf"
EMPTY = {"file_id": None}

_BACKEND = Path(__file__).resolve().parents[2]
_REPO = _BACKEND.parent


def default_manual_paths() -> list[Path]:
    """Places a bundled starter manual may live. Tests replace this with an empty list."""
    return [
        _BACKEND / "manuals" / "user-manual.pdf",
        _REPO / "docs" / "user-manual" / "Asset-Management-System-Admin-User-Manual.pdf",
    ]


def _setting(db: Session) -> dict:
    return get_setting(db, SETTING_KEY, EMPTY)


def current_file(db: Session) -> StoredFile | None:
    file_id = _setting(db).get("file_id")
    if not isinstance(file_id, int):
        return None
    return db.get(StoredFile, file_id)


def metadata(db: Session, user: User) -> dict:
    ensure_default(db)
    row = current_file(db)
    if row is None:
        return {
            "available": False,
            "file_name": None,
            "size_bytes": None,
            "uploaded_by": None,
            "uploaded_at": None,
            "can_upload": user.role == "Admin",
        }
    return {
        "available": True,
        "file_name": row.file_name,
        "size_bytes": row.size_bytes,
        "uploaded_by": row.uploaded_by,
        "uploaded_at": row.uploaded_at,
        "can_upload": user.role == "Admin",
    }


def save_upload(db: Session, upload: UploadFile, user: User) -> StoredFile:
    row = file_store.save_document(
        db,
        upload,
        entity_type=ENTITY_TYPE,
        entity_id=None,
        uploaded_by=user.full_name,
        uploaded_by_email=user.email,
        label="User manual",
    )
    _replace_current(db, row, user.full_name)
    return row


def ensure_default(db: Session) -> StoredFile | None:
    """If nobody has uploaded a manual yet, install the bundled PDF when it is on disk."""
    existing = current_file(db)
    if existing is not None:
        return existing
    path = next((candidate for candidate in default_manual_paths() if candidate.is_file()), None)
    if path is None:
        return None
    data = path.read_bytes()
    if not data.startswith(b"%PDF-"):
        return None
    row = StoredFile(
        entity_type=ENTITY_TYPE,
        entity_id=None,
        label="User manual",
        file_name=file_store.clean_name(path.name, DEFAULT_NAME),
        content_type="application/pdf",
        size_bytes=len(data),
        checksum_sha256=file_store.sha256(data),
        storage_key=f"db:{uuid.uuid4().hex}",
        file_data=data,
        uploaded_by="System",
        uploaded_by_email=None,
    )
    db.add(row)
    db.flush()
    put_setting(db, SETTING_KEY, {"file_id": row.id}, "System")
    db.commit()
    db.refresh(row)
    return row


def load_pdf(db: Session) -> StoredFile:
    ensure_default(db)
    row = current_file(db)
    if row is None:
        raise HTTPException(status_code=404, detail="No user manual has been uploaded yet.")
    return file_store.load(db, row.id)


def _replace_current(db: Session, row: StoredFile, updated_by: str | None) -> None:
    previous = current_file(db)
    db.flush()
    put_setting(db, SETTING_KEY, {"file_id": row.id}, updated_by)
    if previous is not None and previous.id != row.id:
        db.delete(previous)
