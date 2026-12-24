"""Move personal and client placeholder assets onto employee records, then delete them.

These rows were added as inventory so the Assets page could show who had a
personal laptop or a client-company system. That information now lives on the
employee as work_device. Real Dell/Lenovo/HP company assets are left alone.

From the backend folder:

    python -m app.migrate_placeholder_work_devices
    python -m app.migrate_placeholder_work_devices --apply
"""

from __future__ import annotations

import argparse

from sqlalchemy.orm import Session

from app.core.database import SessionLocal
from app.models.asset import Asset, AssetAssignment, AssetRepair, AssetReturn, AssignmentMember
from app.models.employee import Employee
from app.models.files import AssetInspection
from app.services.asset_usage import delete_unused_asset

# Hard-coded so a later brand rename cannot widen the delete.
TARGETS: tuple[tuple[str, str, str, str], ...] = (
    ("AST-LAPTOP-00059", "personal laptop", "personal laptop", "PERSONAL"),
    ("AST-LAPTOP-00068", "personal laptop", "personal laptop", "PERSONAL"),
    ("AST-LAPTOP-00058", "client location", "client location", "CLIENT"),
    ("AST-LAPTOP-00067", "Ltfs system 4", "Ltfs system 4", "CLIENT"),
    ("AST-LAPTOP-00069", "Ltfs system", "Ltfs system", "CLIENT"),
    ("AST-LAPTOP-00085", "Lfts system", "Lfts system", "CLIENT"),
    ("AST-LAPTOP-00086", "lfts system", "lfts system", "CLIENT"),
    ("AST-LAPTOP-00087", "Lfts system 2", "Lfts system 2", "CLIENT"),
    ("AST-DESKTOP-00016", "Lfts desktop", "Lfts desktop", "CLIENT"),
    ("AST-DESKTOP-00017", "Lfts desktop", "Lfts desktop", "CLIENT"),
    ("AST-DESKTOP-00018", "Lfts desktop 3", "Lfts desktop", "CLIENT"),
)


def _norm(value: str | None) -> str:
    return " ".join((value or "").split()).casefold()


def _load_target(db: Session, asset_code: str, brand: str, model: str) -> Asset | None:
    asset = db.query(Asset).filter(Asset.asset_code == asset_code).first()
    if asset is None:
        return None
    if _norm(asset.brand) != _norm(brand) or _norm(asset.model) != _norm(model):
        raise SystemExit(
            f"{asset_code} does not match expected brand/model "
            f"{brand!r} / {model!r} (found {asset.brand!r} / {asset.model!r}). "
            "Nothing was changed."
        )
    return asset


def _holders(db: Session, asset_id: int) -> list[Employee]:
    employee_ids = {
        row[0]
        for row in db.query(AssetAssignment.employee_id)
        .filter(AssetAssignment.asset_id == asset_id, AssetAssignment.employee_id.isnot(None))
        .all()
    }
    employee_ids.update(
        row[0]
        for row in db.query(AssetReturn.employee_id)
        .filter(AssetReturn.asset_id == asset_id, AssetReturn.employee_id.isnot(None))
        .all()
    )
    if not employee_ids:
        return []
    return db.query(Employee).filter(Employee.id.in_(employee_ids)).all()


def _purge_usage(db: Session, asset: Asset) -> None:
    assignment_ids = [
        row[0] for row in db.query(AssetAssignment.id).filter(AssetAssignment.asset_id == asset.id).all()
    ]
    db.query(AssetReturn).filter(AssetReturn.asset_id == asset.id).delete(synchronize_session=False)
    db.query(AssetInspection).filter(AssetInspection.asset_id == asset.id).delete(synchronize_session=False)
    if assignment_ids:
        db.query(AssignmentMember).filter(AssignmentMember.assignment_id.in_(assignment_ids)).delete(
            synchronize_session=False
        )
        db.query(AssetAssignment).filter(AssetAssignment.id.in_(assignment_ids)).delete(
            synchronize_session=False
        )
    db.query(AssetRepair).filter(AssetRepair.asset_id == asset.id).delete(synchronize_session=False)
    db.flush()


def run(db: Session, *, apply: bool) -> int:
    planned: list[tuple[Asset, str, list[Employee]]] = []
    missing: list[str] = []
    for code, brand, model, work_device in TARGETS:
        asset = _load_target(db, code, brand, model)
        if asset is None:
            missing.append(code)
            continue
        planned.append((asset, work_device, _holders(db, asset.id)))

    print("Placeholder assets to move off inventory:")
    if not planned:
        print("  none")
    for asset, work_device, holders in planned:
        names = ", ".join(f"{emp.name} ({emp.employee_code})" for emp in holders) or "unassigned"
        print(f"  - {asset.asset_code}  {asset.brand} / {asset.model}  -> {work_device}  [{names}]")
    if missing:
        print("Already gone:")
        for code in missing:
            print(f"  - {code}")

    placeholder_ids = {asset.id for asset, _kind, _holders in planned}
    # Employees who still hold a real company asset after the placeholders go.
    still_holding_company = {
        row[0]
        for row in db.query(AssetAssignment.employee_id)
        .filter(
            AssetAssignment.returned_date.is_(None),
            AssetAssignment.employee_id.isnot(None),
            AssetAssignment.asset_id.notin_(placeholder_ids or [-1]),
        )
        .all()
    }

    if not apply:
        print("\nDry run only. Nothing was changed. Run again with --apply to write.")
        return 0

    for asset, work_device, holders in planned:
        for emp in holders:
            if not emp.work_device:
                emp.work_device = work_device
        _purge_usage(db, asset)
        delete_unused_asset(db, asset)
    db.flush()

    for emp in db.query(Employee).filter(Employee.id.in_(still_holding_company or [-1])).all():
        if not emp.work_device:
            emp.work_device = "COMPANY"

    db.commit()
    print(f"Removed {len(planned)} placeholder asset(s).")
    print(f"Marked {len(still_holding_company)} employee(s) as Company asset where it was empty.")
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Write the employee flags and delete the placeholders")
    args = parser.parse_args()
    db = SessionLocal()
    try:
        raise SystemExit(run(db, apply=args.apply))
    finally:
        db.close()


if __name__ == "__main__":
    main()
