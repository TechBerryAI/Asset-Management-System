"""One interface for saving and serving files (photos, invoices, quotes).

Bytes live in PostgreSQL today. Moving to cloud storage later changes this module
only: callers keep using save_photo / save_document / load / verify.
"""

from __future__ import annotations

import hashlib
import io
import re
import uuid
from dataclasses import dataclass
from pathlib import Path

from fastapi import HTTPException, UploadFile
from PIL import Image, ImageOps, UnidentifiedImageError
from sqlalchemy.orm import Session, undefer

from app.core.config import get_settings
from app.models.files import StoredFile

MAX_PHOTO_EDGE = 1600
THUMB_EDGE = 320
JPEG_QUALITY = 85
# A photo larger than this many pixels is refused before it is decoded (decompression bomb).
MAX_PIXELS = 60_000_000
Image.MAX_IMAGE_PIXELS = MAX_PIXELS

# Any image is accepted: the type or the extension must look like an image, and the file
# must then decode as one (Pillow reads JPG, PNG, WEBP, GIF, BMP, TIFF, AVIF, ICO and more).
PHOTO_SUFFIXES = {
    ".jpg", ".jpeg", ".jfif", ".png", ".webp", ".gif", ".bmp", ".tif", ".tiff",
    ".heic", ".heif", ".avif", ".ico",
}
DOCUMENT_TYPES = {
    "application/pdf": (b"%PDF-",),
}
_UNSAFE = re.compile(r"[^A-Za-z0-9._-]+")

try:  # HEIC from iPhones, when the optional pillow-heif package is installed.
    from pillow_heif import register_heif_opener  # type: ignore[import-not-found]

    register_heif_opener()
    HEIC_SUPPORTED = True
except Exception:  # noqa: BLE001
    HEIC_SUPPORTED = False


def clean_name(name: str | None, fallback: str = "file") -> str:
    base = Path(name or "").name
    cleaned = _UNSAFE.sub("_", base).strip("._")
    return cleaned[:180] or fallback


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _limit() -> int:
    return get_settings().max_upload_bytes


def _read(upload: UploadFile) -> bytes:
    data = upload.file.read(_limit() + 1)
    if not data:
        raise HTTPException(status_code=400, detail=f"{upload.filename or 'File'} is empty")
    if len(data) > _limit():
        mb = _limit() // (1024 * 1024)
        raise HTTPException(status_code=400, detail=f"{upload.filename or 'File'} is larger than {mb} MB")
    return data


@dataclass
class PreparedPhoto:
    data: bytes
    thumbnail: bytes
    width: int
    height: int
    name: str = ""


def prepare_photo(data: bytes, filename: str | None = None) -> PreparedPhoto:
    """Decode, turn upright, strip metadata (GPS etc.), shrink to 1600 px and make a thumbnail."""
    suffix = Path(filename or "").suffix.lower()
    if suffix in {".heic", ".heif"} and not HEIC_SUPPORTED:
        raise HTTPException(
            status_code=400,
            detail="HEIC photos cannot be read on this server. Set the phone camera to JPG "
            "('Most compatible') or upload from the browser camera button.",
        )
    try:
        with Image.open(io.BytesIO(data)) as probe:
            probe.verify()
        image = Image.open(io.BytesIO(data))
        image.load()
    except Image.DecompressionBombError as exc:
        raise HTTPException(status_code=400, detail="Photo is too large to process") from exc
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError) as exc:
        raise HTTPException(
            status_code=400, detail=f"{filename or 'File'} is not an image this server can read. Use JPG, PNG, WEBP, GIF, BMP or TIFF."
        ) from exc
    image = ImageOps.exif_transpose(image)
    if image.mode not in ("RGB", "L"):
        background = Image.new("RGB", image.size, "white")
        rgba = image.convert("RGBA")
        background.paste(rgba, mask=rgba.split()[-1])
        image = background
    elif image.mode == "L":
        image = image.convert("RGB")
    image.thumbnail((MAX_PHOTO_EDGE, MAX_PHOTO_EDGE), Image.Resampling.LANCZOS)
    out = io.BytesIO()
    image.save(out, format="JPEG", quality=JPEG_QUALITY, optimize=True)
    thumb = image.copy()
    thumb.thumbnail((THUMB_EDGE, THUMB_EDGE), Image.Resampling.LANCZOS)
    thumb_out = io.BytesIO()
    thumb.save(thumb_out, format="JPEG", quality=80, optimize=True)
    return PreparedPhoto(out.getvalue(), thumb_out.getvalue(), image.width, image.height)


def check_photo_upload(upload: UploadFile) -> PreparedPhoto:
    """Validate and convert one uploaded photo without storing it (so a bad photo stops
    the whole action before anything is saved)."""
    declared = (upload.content_type or "").split(";")[0].strip().lower()
    suffix = Path(upload.filename or "").suffix.lower()
    if not declared.startswith("image/") and suffix not in PHOTO_SUFFIXES:
        raise HTTPException(status_code=400, detail=f"{upload.filename or 'File'} must be an image")
    prepared = prepare_photo(_read(upload), upload.filename)
    prepared.name = f"{Path(clean_name(upload.filename, 'photo')).stem}.jpg"
    return prepared


def store_photo(
    db: Session,
    prepared: PreparedPhoto,
    *,
    entity_type: str,
    entity_id: int | None,
    label: str | None,
    uploaded_by: str | None,
    uploaded_by_email: str | None,
) -> StoredFile:
    row = StoredFile(
        entity_type=entity_type,
        entity_id=entity_id,
        label=(label or "").strip()[:60] or None,
        file_name=prepared.name or "photo.jpg",
        content_type="image/jpeg",
        size_bytes=len(prepared.data),
        checksum_sha256=sha256(prepared.data),
        storage_key=f"db:{uuid.uuid4().hex}",
        width=prepared.width,
        height=prepared.height,
        file_data=prepared.data,
        thumbnail_data=prepared.thumbnail,
        uploaded_by=uploaded_by,
        uploaded_by_email=uploaded_by_email,
    )
    db.add(row)
    return row


def save_document(
    db: Session,
    upload: UploadFile,
    *,
    entity_type: str,
    entity_id: int | None,
    uploaded_by: str | None,
    uploaded_by_email: str | None,
    label: str | None = None,
    allowed: dict[str, tuple[bytes, ...]] | None = None,
) -> StoredFile:
    """Store a document as uploaded (no conversion). The content must match its type."""
    allowed = allowed or DOCUMENT_TYPES
    data = _read(upload)
    content_type = next((ct for ct, magic in allowed.items() if any(data.startswith(m) for m in magic)), None)
    if content_type is None:
        kinds = ", ".join(sorted(ct.split("/")[-1].upper() for ct in allowed))
        raise HTTPException(status_code=400, detail=f"{upload.filename or 'File'} must be a {kinds} file")
    row = StoredFile(
        entity_type=entity_type,
        entity_id=entity_id,
        label=label,
        file_name=clean_name(upload.filename, "document"),
        content_type=content_type,
        size_bytes=len(data),
        checksum_sha256=sha256(data),
        storage_key=f"db:{uuid.uuid4().hex}",
        file_data=data,
        uploaded_by=uploaded_by,
        uploaded_by_email=uploaded_by_email,
    )
    db.add(row)
    return row


def load(db: Session, file_id: int, *, thumbnail: bool = False) -> StoredFile:
    column = StoredFile.thumbnail_data if thumbnail else StoredFile.file_data
    row = db.query(StoredFile).options(undefer(column)).filter(StoredFile.id == file_id).first()
    if row is None:
        raise HTTPException(status_code=404, detail="File not found")
    return row


def verify(db: Session, file_id: int) -> tuple[StoredFile, bool]:
    row = load(db, file_id)
    return row, sha256(row.file_data or b"") == row.checksum_sha256
