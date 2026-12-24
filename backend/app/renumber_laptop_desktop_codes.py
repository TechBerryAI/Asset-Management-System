"""Give existing laptops and desktops one shared asset-number series.

Registration order (assets.id) decides the number:
  first laptop  -> AST-LAPTOP-00001
  next desktop  -> AST-DESKTOP-00002
  next laptop   -> AST-LAPTOP-00003

Other asset types are left alone. Integer primary keys do not change.

From the backend folder:

    python -m app.renumber_laptop_desktop_codes
    python -m app.renumber_laptop_desktop_codes --apply
"""

from __future__ import annotations

import argparse

from sqlalchemy.orm import Session, joinedload

from app.core.database import SessionLocal
from app.models.asset import Asset, AssetType
from app.models.integration import AssetTicket
from app.services.codes import is_computer_type

TEMP_PREFIX = "TMP-PC-"


def _computer_assets(db: Session) -> list[Asset]:
    rows = (
        db.query(Asset)
        .options(joinedload(Asset.asset_type))
        .join(AssetType, AssetType.id == Asset.asset_type_id)
        .filter(AssetType.code.in_(("LAPTOP", "DESKTOP")))
        .order_by(Asset.id)
        .all()
    )
    return [asset for asset in rows if is_computer_type(asset.asset_type)]


def _planned_code(asset: Asset, number: int) -> str:
    return f"AST-{asset.asset_type.code.upper()}-{number:05d}"


def run(db: Session, *, apply: bool) -> int:
    assets = _computer_assets(db)
    mapping = [(asset, asset.asset_code, _planned_code(asset, index)) for index, asset in enumerate(assets, start=1)]
    changes = [(asset, old, new) for asset, old, new in mapping if old != new]

    print(f"Laptop/desktop assets: {len(assets)}")
    print(f"Codes to rewrite: {len(changes)}")
    for asset, old, new in changes[:20]:
        print(f"  {old} -> {new}  (id={asset.id})")
    if len(changes) > 20:
        print(f"  ... and {len(changes) - 20} more")
    if assets:
        print(f"Next laptop/desktop number after this: {len(assets) + 1:05d}")

    if not apply:
        print("\nDry run only. Nothing was changed. Run again with --apply to write.")
        return 0

    old_to_new = {old: new for _asset, old, new in mapping}
    for asset, _old, _new in mapping:
        asset.asset_code = f"{TEMP_PREFIX}{asset.id}"
    db.flush()
    for asset, _old, new in mapping:
        asset.asset_code = new
    db.flush()

    tickets = db.query(AssetTicket).filter(AssetTicket.asset_code_hint.isnot(None)).all()
    for ticket in tickets:
        hint = (ticket.asset_code_hint or "").strip()
        if hint in old_to_new:
            ticket.asset_code_hint = old_to_new[hint]

    db.commit()
    print(f"Rewrote {len(changes)} laptop/desktop code(s).")
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Write the new codes")
    args = parser.parse_args()
    db = SessionLocal()
    try:
        raise SystemExit(run(db, apply=args.apply))
    finally:
        db.close()


if __name__ == "__main__":
    main()
