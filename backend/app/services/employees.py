from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.models.asset import AssetAssignment, AssetHistory, AssetReturn, AssignmentMember


def employee_has_open_assignments(db: Session, employee_id: int) -> bool:
    personal = (
        db.query(AssetAssignment.id)
        .filter(
            AssetAssignment.employee_id == employee_id,
            AssetAssignment.returned_date.is_(None),
        )
        .first()
    )
    if personal:
        return True
    team = (
        db.query(AssignmentMember.id)
        .join(AssetAssignment, AssetAssignment.id == AssignmentMember.assignment_id)
        .filter(
            AssignmentMember.employee_id == employee_id,
            AssetAssignment.returned_date.is_(None),
            AssetAssignment.assignment_kind == "team",
        )
        .first()
    )
    return team is not None


def employee_is_removed(emp) -> bool:
    return emp is not None and emp.removed_at is not None


def employee_has_asset_history(db: Session, employee_id: int) -> bool:
    """True when the employee ever held an asset, alone or in a team, or appears in history."""
    checks = (
        db.query(AssetAssignment.id).filter(AssetAssignment.employee_id == employee_id),
        db.query(AssignmentMember.id).filter(AssignmentMember.employee_id == employee_id),
        db.query(AssetReturn.id).filter(AssetReturn.employee_id == employee_id),
        db.query(AssetHistory.id).filter(
            or_(AssetHistory.from_employee_id == employee_id, AssetHistory.to_employee_id == employee_id)
        ),
    )
    return any(query.first() is not None for query in checks)


def _existing_spelling(db: Session, column, cleaned: str) -> str | None:
    key = cleaned.casefold()
    for (existing,) in db.query(column).filter(column.isnot(None)).distinct().all():
        if existing and " ".join(existing.split()).casefold() == key:
            return " ".join(existing.split())
    return None


def canonical_value(db: Session, column, value: str | None) -> str | None:
    """Reuse the spelling already in use for this value, ignoring capitals and extra spaces.

    " technical" and "TECHNICAL" both become an existing "Technical", so a typo in case
    or spacing never creates a second department (and a second team) or location.
    """
    if value is None:
        return None
    cleaned = " ".join(value.split())
    if not cleaned:
        return cleaned
    return _existing_spelling(db, column, cleaned) or cleaned


def canonical_location(db: Session, value: str | None) -> str | None:
    """A location in the spelling already used by employees, else by other assets.

    Retired names such as Mahape and TECHBERRY are rewritten first, so they do
    not come back as a second copy of Mahape-Onsite or Techberry OFFICE.
    """
    from app.models.asset import Asset
    from app.models.employee import Employee
    from app.services.locations import preferred_location

    if value is None or not value.strip():
        return None
    cleaned = preferred_location(value)
    return (
        _existing_spelling(db, Employee.location, cleaned)
        or _existing_spelling(db, Asset.location, cleaned)
        or cleaned
    )
