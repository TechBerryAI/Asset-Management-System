"""Move retired site names onto the locations that remain.

Mahape becomes Mahape-Onsite. TECHBERRY, Techberry Infotech, and mixed-case
Techberry office become Techberry OFFICE. Techberry OFFICE/CLIENT is left alone.

From the backend folder:

    python -m app.merge_retired_locations
    python -m app.merge_retired_locations --apply
"""

from __future__ import annotations

import argparse

from sqlalchemy.orm import Session

from app.core.database import SessionLocal
from app.models.asset import Asset
from app.models.employee import Employee
from app.services.locations import clean_location, preferred_location, sync_assets_held_by


def _needs_rewrite(value: str | None) -> bool:
    cleaned = clean_location(value)
    return bool(cleaned) and preferred_location(cleaned) != cleaned


def preview(db: Session) -> tuple[list[Employee], list[Asset]]:
    employees = [emp for emp in db.query(Employee).order_by(Employee.id).all() if _needs_rewrite(emp.location)]
    assets = [asset for asset in db.query(Asset).order_by(Asset.id).all() if _needs_rewrite(asset.location)]
    return employees, assets


def apply(db: Session) -> tuple[int, int]:
    employees, assets = preview(db)
    moved_ids: list[int] = []
    for emp in employees:
        emp.location = preferred_location(emp.location)[:100]
        moved_ids.append(emp.id)
    db.flush()
    for employee_id in moved_ids:
        sync_assets_held_by(db, employee_id)
    leftover = 0
    for asset in assets:
        rewritten = preferred_location(asset.location)[:100]
        if clean_location(asset.location) != rewritten:
            asset.location = rewritten
            leftover += 1
    db.commit()
    return len(employees), leftover


def main() -> None:
    parser = argparse.ArgumentParser(description="Rewrite retired employee and asset locations.")
    parser.add_argument("--apply", action="store_true", help="Write the changes. Without this, only print them.")
    args = parser.parse_args()
    db = SessionLocal()
    try:
        employees, assets = preview(db)
        print(f"Employees to move: {len(employees)}")
        for emp in employees:
            print(f"  {emp.employee_code}: {emp.location!r} -> {preferred_location(emp.location)!r}")
        print(f"Assets to move: {len(assets)}")
        for asset in assets:
            print(f"  {asset.asset_code}: {asset.location!r} -> {preferred_location(asset.location)!r}")
        if not args.apply:
            print("Dry run. Re-run with --apply to write.")
            return
        moved_employees, moved_assets = apply(db)
        print(f"Updated {moved_employees} employees and {moved_assets} assets.")
    finally:
        db.close()


if __name__ == "__main__":
    main()
