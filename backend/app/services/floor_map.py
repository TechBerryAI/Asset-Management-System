"""Floor-map and server-room PDFs shown together in Settings. Every signed-in user can open them."""

from __future__ import annotations

import uuid
from pathlib import Path

from fastapi import HTTPException, UploadFile
from sqlalchemy.orm import Session

from app.models.files import StoredFile
from app.models.user import User
from app.services import file_store
from app.services.app_settings import get_setting, put_setting

EMPTY = {"file_id": None}
_BACKEND = Path(__file__).resolve().parents[2]

DOCS = {
    "floor_map": {
        "setting_key": "floor_map",
        "entity_type": "floor_map",
        "default_name": "Floor-Map.pdf",
        "label": "Floor map",
        "missing": "No floor map has been uploaded yet.",
    },
    "server_room": {
        "setting_key": "server_room",
        "entity_type": "server_room",
        "default_name": "Server-Room.pdf",
        "label": "Server room",
        "missing": "No server room PDF has been uploaded yet.",
    },
}


def default_map_paths() -> list[Path]:
    """Places a bundled starter floor map may live. Tests replace this with an empty list."""
    return [_BACKEND / "manuals" / "floor-map.pdf"]


def default_server_room_paths() -> list[Path]:
    """Places a bundled starter server-room PDF may live. Tests replace this with an empty list."""
    return [_BACKEND / "manuals" / "server-room.pdf"]


def _doc(kind: str) -> dict:
    spec = DOCS.get(kind)
    if spec is None:
        raise HTTPException(status_code=404, detail="Unknown floor map document.")
    return spec


def _paths(kind: str) -> list[Path]:
    return default_server_room_paths() if kind == "server_room" else default_map_paths()


def _setting(db: Session, kind: str) -> dict:
    return get_setting(db, _doc(kind)["setting_key"], EMPTY)


def current_file(db: Session, kind: str = "floor_map") -> StoredFile | None:
    file_id = _setting(db, kind).get("file_id")
    if not isinstance(file_id, int):
        return None
    return db.get(StoredFile, file_id)


def metadata(db: Session, user: User, kind: str = "floor_map") -> dict:
    ensure_default(db, kind)
    row = current_file(db, kind)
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


def save_upload(db: Session, upload: UploadFile, user: User, kind: str = "floor_map") -> StoredFile:
    spec = _doc(kind)
    row = file_store.save_document(
        db,
        upload,
        entity_type=spec["entity_type"],
        entity_id=None,
        uploaded_by=user.full_name,
        uploaded_by_email=user.email,
        label=spec["label"],
    )
    _replace_current(db, row, user.full_name, kind)
    return row


def ensure_default(db: Session, kind: str = "floor_map") -> StoredFile | None:
    """If nobody has uploaded this PDF yet, install the bundled file when it is on disk."""
    spec = _doc(kind)
    existing = current_file(db, kind)
    if existing is not None:
        return existing
    path = next((candidate for candidate in _paths(kind) if candidate.is_file()), None)
    if path is None:
        return None
    data = path.read_bytes()
    if not data.startswith(b"%PDF-"):
        return None
    row = StoredFile(
        entity_type=spec["entity_type"],
        entity_id=None,
        label=spec["label"],
        file_name=file_store.clean_name(path.name, spec["default_name"]),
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
    put_setting(db, spec["setting_key"], {"file_id": row.id}, "System")
    db.commit()
    db.refresh(row)
    return row


def load_pdf(db: Session, kind: str = "floor_map") -> StoredFile:
    ensure_default(db, kind)
    row = current_file(db, kind)
    if row is None:
        raise HTTPException(status_code=404, detail=_doc(kind)["missing"])
    return file_store.load(db, row.id)


def _replace_current(db: Session, row: StoredFile, updated_by: str | None, kind: str) -> None:
    previous = current_file(db, kind)
    db.flush()
    put_setting(db, _doc(kind)["setting_key"], {"file_id": row.id}, updated_by)
    if previous is not None and previous.id != row.id:
        db.delete(previous)
