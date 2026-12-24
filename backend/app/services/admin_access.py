"""Approved Admin and USB access: who has it, until the next review, and the approval proof."""

from __future__ import annotations

import uuid
from pathlib import Path

from fastapi import HTTPException, UploadFile
from sqlalchemy.orm import Session

from app.models.files import AppSetting, StoredFile
from app.models.user import User
from app.services import file_store
from app.services.app_settings import get_setting, put_setting

SETTING_KEY = "admin_access"
ENTITY_TYPE = "admin_access"
DEFAULT_NAME = "Admin-USB-Access-Approval.png"

_BACKEND = Path(__file__).resolve().parents[2]

DEFAULT_USERS = [
    "Rahul Roshan",
    "Chetan Gore",
    "Manohar Naik",
    "Nikhil Raut",
    "Raj Kadam",
    "Kunal Kolambkar",
    "Suyoug Yadav",
    "Ganesh Gupta",
    "Ankur Rahate",
]

DEFAULT_RECORD = {
    "status": "Approved",
    "access_type": "Admin & USB access",
    "duration": "6 months",
    "subject": "Need Approval for Admin & USB Access",
    "requested_by": "Chetan Gore",
    "requested_by_email": "chetan.gore@techberryinfotech.com",
    "requested_at": "2026-12-21",
    "approved_by": "Unmesh Tari",
    "approved_by_title": "Director",
    "approved_by_email": "unmesh.tari@techberryinfotech.com",
    "approved_at": "2026-12-21",
    "next_review": "2027-06-20",
    "users": [{"name": name} for name in DEFAULT_USERS],
    "file_id": None,
}

def default_proof_paths() -> list[Path]:
    """Places a bundled starter approval proof may live. Tests replace this with an empty list."""
    return [_BACKEND / "manuals" / "admin-usb-access.png"]


def _setting(db: Session) -> dict:
    return get_setting(db, SETTING_KEY, DEFAULT_RECORD)


def current_file(db: Session) -> StoredFile | None:
    file_id = _setting(db).get("file_id")
    if not isinstance(file_id, int):
        return None
    return db.get(StoredFile, file_id)


def metadata(db: Session, user: User) -> dict:
    ensure_default(db)
    record = _setting(db)
    row = current_file(db)
    users = record.get("users") if isinstance(record.get("users"), list) else DEFAULT_RECORD["users"]
    clean_users = []
    for item in users:
        if isinstance(item, dict) and str(item.get("name") or "").strip():
            clean_users.append({"name": str(item["name"]).strip()})
        elif isinstance(item, str) and item.strip():
            clean_users.append({"name": item.strip()})
    return {
        "status": record.get("status") or DEFAULT_RECORD["status"],
        "access_type": record.get("access_type") or DEFAULT_RECORD["access_type"],
        "duration": record.get("duration") or DEFAULT_RECORD["duration"],
        "subject": record.get("subject") or DEFAULT_RECORD["subject"],
        "requested_by": record.get("requested_by") or DEFAULT_RECORD["requested_by"],
        "requested_by_email": record.get("requested_by_email") or DEFAULT_RECORD["requested_by_email"],
        "requested_at": record.get("requested_at") or DEFAULT_RECORD["requested_at"],
        "approved_by": record.get("approved_by") or DEFAULT_RECORD["approved_by"],
        "approved_by_title": record.get("approved_by_title") or DEFAULT_RECORD["approved_by_title"],
        "approved_by_email": record.get("approved_by_email") or DEFAULT_RECORD["approved_by_email"],
        "approved_at": record.get("approved_at") or DEFAULT_RECORD["approved_at"],
        "next_review": record.get("next_review") or DEFAULT_RECORD["next_review"],
        "users": clean_users or DEFAULT_RECORD["users"],
        "proof": {
            "available": row is not None,
            "file_name": row.file_name if row else None,
            "size_bytes": row.size_bytes if row else None,
            "content_type": row.content_type if row else None,
            "uploaded_by": row.uploaded_by if row else None,
            "uploaded_at": row.uploaded_at if row else None,
        },
        "can_upload": user.role == "Admin",
    }


def save_upload(db: Session, upload: UploadFile, user: User) -> StoredFile:
    data = file_store._read(upload)
    content_type = _proof_type(data, upload.filename)
    row = StoredFile(
        entity_type=ENTITY_TYPE,
        entity_id=None,
        label="Admin and USB access approval",
        file_name=file_store.clean_name(upload.filename, DEFAULT_NAME),
        content_type=content_type,
        size_bytes=len(data),
        checksum_sha256=file_store.sha256(data),
        storage_key=f"db:{uuid.uuid4().hex}",
        file_data=data,
        uploaded_by=user.full_name,
        uploaded_by_email=user.email,
    )
    db.add(row)
    _replace_current(db, row, user.full_name)
    return row


def ensure_default(db: Session) -> StoredFile | None:
    """Install the approved list and the bundled proof when this workspace has none yet."""
    record = _setting(db)
    stored = db.get(AppSetting, SETTING_KEY)
    if stored is None:
        put_setting(db, SETTING_KEY, {**DEFAULT_RECORD, "file_id": record.get("file_id")}, "System")
        db.commit()
        record = _setting(db)

    existing = current_file(db)
    if existing is not None:
        return existing
    path = next((candidate for candidate in default_proof_paths() if candidate.is_file()), None)
    if path is None:
        return None
    data = path.read_bytes()
    content_type = _proof_type(data, path.name)
    row = StoredFile(
        entity_type=ENTITY_TYPE,
        entity_id=None,
        label="Admin and USB access approval",
        file_name=file_store.clean_name(path.name, DEFAULT_NAME),
        content_type=content_type,
        size_bytes=len(data),
        checksum_sha256=file_store.sha256(data),
        storage_key=f"db:{uuid.uuid4().hex}",
        file_data=data,
        uploaded_by="System",
        uploaded_by_email=None,
    )
    db.add(row)
    db.flush()
    next_record = {**DEFAULT_RECORD, **{k: record.get(k, DEFAULT_RECORD[k]) for k in DEFAULT_RECORD if k != "file_id"}}
    next_record["file_id"] = row.id
    put_setting(db, SETTING_KEY, next_record, "System")
    db.commit()
    db.refresh(row)
    return row


def load_proof(db: Session) -> StoredFile:
    ensure_default(db)
    row = current_file(db)
    if row is None:
        raise HTTPException(status_code=404, detail="No approval proof has been uploaded yet.")
    return file_store.load(db, row.id)


def _replace_current(db: Session, row: StoredFile, updated_by: str | None) -> None:
    previous = current_file(db)
    record = _setting(db)
    db.flush()
    next_record = {**DEFAULT_RECORD, **{k: record.get(k, DEFAULT_RECORD[k]) for k in DEFAULT_RECORD if k != "file_id"}}
    next_record["file_id"] = row.id
    put_setting(db, SETTING_KEY, next_record, updated_by)
    if previous is not None and previous.id != row.id:
        db.delete(previous)


def _proof_type(data: bytes, filename: str | None) -> str:
    if data.startswith(b"%PDF-"):
        return "application/pdf"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return "image/webp"
    raise HTTPException(
        status_code=400,
        detail=f"{filename or 'File'} must be a PDF, PNG, JPG or WEBP file",
    )
