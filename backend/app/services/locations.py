"""One location for an assigned asset: where the employee is."""

from datetime import datetime, timezone

from sqlalchemy.orm import Session, joinedload

from app.models.asset import Asset, AssetAssignment, AssignmentMember
from app.models.employee import Employee


def clean_location(value: str | None) -> str:
    return " ".join((value or "").split())


# Older spellings that should land on the site name already in use.
LOCATION_ALIASES = {
    "mahape": "Mahape-Onsite",
    "techberry": "Techberry OFFICE",
    "techberry infotech": "Techberry OFFICE",
    "techberry office": "Techberry OFFICE",
}


def preferred_location(value: str | None) -> str:
    """Collapse spaces and map a retired site name onto the remaining one."""
    cleaned = clean_location(value)
    if not cleaned:
        return cleaned
    return LOCATION_ALIASES.get(cleaned.casefold(), cleaned)


def holder_place(people: list[Employee]) -> str:
    """Distinct employee locations, in employee-name order."""
    ordered = sorted(people, key=lambda person: ((person.name or "").casefold(), person.id))
    places: list[str] = []
    seen: set[str] = set()
    for person in ordered:
        text = preferred_location(person.location)
        key = text.casefold()
        if text and key not in seen:
            seen.add(key)
            places.append(text)
    return ", ".join(places)


def people_for_assignment(asn: AssetAssignment | None) -> list[Employee]:
    if asn is None:
        return []
    if asn.assignment_kind == "team":
        return [member.employee for member in asn.members if member.employee]
    if asn.employee:
        return [asn.employee]
    return []


SERVER_ROOM_LOCATION = "Server Room"


def apply_holder_location(asset: Asset, people: list[Employee]) -> None:
    """Copy the employee's location onto the asset. Unassigned assets are left as they are."""
    if asset.in_server_room:
        return
    place = holder_place(people)
    if not place:
        return
    place = place[:100]
    if clean_location(asset.location) == place:
        return
    asset.location = place
    asset.updated_at = datetime.now(timezone.utc)


def _assignment_query(db: Session):
    return db.query(AssetAssignment).options(
        joinedload(AssetAssignment.asset),
        joinedload(AssetAssignment.employee),
        joinedload(AssetAssignment.members).joinedload(AssignmentMember.employee),
    )


def open_assignment(db: Session, asset_id: int) -> AssetAssignment | None:
    return (
        _assignment_query(db)
        .filter(AssetAssignment.asset_id == asset_id, AssetAssignment.returned_date.is_(None))
        .first()
    )


def sync_asset_to_holder(db: Session, asset: Asset) -> None:
    asn = open_assignment(db, asset.id)
    apply_holder_location(asset, people_for_assignment(asn))


def sync_assets_held_by(db: Session, employee_id: int) -> None:
    rows = (
        _assignment_query(db)
        .outerjoin(AssignmentMember, AssignmentMember.assignment_id == AssetAssignment.id)
        .filter(
            AssetAssignment.returned_date.is_(None),
            (AssetAssignment.employee_id == employee_id) | (AssignmentMember.employee_id == employee_id),
        )
        .all()
    )
    seen: set[int] = set()
    for asn in rows:
        if asn.id in seen or asn.asset is None:
            continue
        seen.add(asn.id)
        apply_holder_location(asn.asset, people_for_assignment(asn))


def sync_open_assignment_locations(db: Session) -> int:
    """Make every currently assigned asset use its employee's location."""
    rows = _assignment_query(db).filter(AssetAssignment.returned_date.is_(None)).all()
    changed = 0
    seen: set[int] = set()
    for asn in rows:
        if asn.id in seen or asn.asset is None:
            continue
        seen.add(asn.id)
        before = asn.asset.location
        apply_holder_location(asn.asset, people_for_assignment(asn))
        if asn.asset.location != before:
            changed += 1
    if changed:
        db.commit()
    return changed
