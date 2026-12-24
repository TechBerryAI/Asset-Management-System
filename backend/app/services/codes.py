import re

from sqlalchemy import Integer, cast, func
from sqlalchemy.orm import Session

from app.models.asset import Asset, AssetAssignment, AssetType
from app.models.employee import Employee
from app.models.vendor import Vendor
from app.services.labels import is_other_asset_type


def _highest_number(db: Session, column, prefix: str) -> int:
    """Largest trailing number among codes that start with prefix.

    Count-based codes collide once a row is deleted, so the next code always
    follows the highest one in use. PostgreSQL substring(text, pattern) returns
    the regex match.
    """
    trailing_number = cast(func.substring(column, r"([0-9]+)$"), Integer)
    return db.query(func.max(trailing_number)).filter(column.like(f"{prefix}%")).scalar() or 0


def next_employee_code(db: Session) -> str:
    return f"EMP{_highest_number(db, Employee.employee_code, 'EMP') + 1:05d}"


def next_vendor_code(db: Session) -> str:
    return f"VEN-{_highest_number(db, Vendor.vendor_code, 'VEN-') + 1:03d}"


# Laptops and desktops share one number series. The first laptop is 1, the next
# desktop is 2, and so on. Other types still count only within their own prefix.
COMPUTER_TYPE_CODES = frozenset({"LAPTOP", "DESKTOP"})


def is_computer_type(asset_type: AssetType | str | None) -> bool:
    code = asset_type.code if isinstance(asset_type, AssetType) else asset_type
    return (code or "").strip().upper() in COMPUTER_TYPE_CODES


def _highest_computer_number(db: Session) -> int:
    laptop = _highest_number(db, Asset.asset_code, "AST-LAPTOP-")
    desktop = _highest_number(db, Asset.asset_code, "AST-DESKTOP-")
    return max(laptop, desktop)


def next_asset_code(db: Session, asset_type: AssetType) -> str:
    """Next AST-{TYPE}-##### from the highest existing suffix, not the latest id.

    Latest-id generation reused a deleted high code while older gaps remained, and
    could collide after codes were compacted out of id order. Follow the highest
    trailing number still in use, same as employees and vendors.

    Laptop and desktop share that highest number, so a desktop registered after
    laptop 1 becomes AST-DESKTOP-00002 rather than AST-DESKTOP-00001.
    """
    prefix = f"AST-{asset_type.code}-"
    if is_computer_type(asset_type):
        return f"{prefix}{_highest_computer_number(db) + 1:05d}"
    return f"{prefix}{_highest_number(db, Asset.asset_code, prefix) + 1:05d}"


def next_assignment_code(db: Session) -> str:
    """Next ASN-##### from the highest existing code, not the row count.

    Count-based codes collide after assignment rows are deleted.
    """
    return f"ASN-{_highest_number(db, AssetAssignment.assignment_code, '') + 1:05d}"


def code_from_type_name(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9]+", "", name).upper()
    if len(cleaned) < 2:
        cleaned = (cleaned + "XX")[:2]
    return cleaned[:10]


def resolve_or_create_asset_type(db: Session, name: str) -> AssetType:
    cleaned_name = " ".join(name.split()).strip()
    if not cleaned_name:
        raise ValueError("Custom asset type name is required")

    existing = (
        db.query(AssetType)
        .filter(func.lower(AssetType.name) == cleaned_name.lower())
        .first()
    )
    if existing:
        if is_other_asset_type(code=existing.code, name=existing.name):
            raise ValueError("Please enter a specific asset type name")
        existing.is_active = True
        return existing

    base = code_from_type_name(cleaned_name)
    if is_other_asset_type(code=base):
        base = "CUSTOM"
    code = base
    suffix = 1
    while db.query(AssetType).filter(AssetType.code == code).first():
        tail = str(suffix)
        code = f"{base[: 10 - len(tail)]}{tail}"
        suffix += 1

    asset_type = AssetType(code=code, name=cleaned_name, is_active=True)
    db.add(asset_type)
    db.flush()
    return asset_type
