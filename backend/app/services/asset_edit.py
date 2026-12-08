from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from app.models.asset import Asset, AssetSpecification
from app.schemas.asset import AssetUpdate
from app.services.audit_trail import set_reason
from app.services.employees import canonical_location
from app.services.history import append_history
from app.services.locations import holder_place, open_assignment, people_for_assignment
from app.services.vendors import require_purchasable_vendor
from app.services.warranty import apply_warranty

ASSET_FIELDS = (
    "vendor_id",
    "brand",
    "model",
    "serial_number",
    "purchase_date",
    "purchase_cost",
    "received_date",
    "first_active_date",
    "in_service_date",
    "manufacturing_date",
    "location",
    "condition",
    "notes",
    "warranty_months",
)

# Worst last. Moving an asset to a later condition is "making it worse".
CONDITION_RANK = {
    "New": 0,
    "Refurbished": 1,
    "Fair": 2,
    "Damaged": 3,
    "Beyond Repair": 4,
    "Obsolete": 5,
}
SENSITIVE_FIELDS = {
    "purchase_cost": "purchase cost",
    "purchase_date": "purchase date",
    "warranty_months": "warranty",
}
REASON_REQUIRED = "A reason is required for this change"


def condition_worsened(old: str | None, new: str | None) -> bool:
    if not old or not new or old == new:
        return False
    return CONDITION_RANK.get(new, -1) > CONDITION_RANK.get(old, 99)


def sensitive_changes(asset: Asset, data: dict) -> list[str]:
    """Edits that need a reason: a recorded cost, purchase date or warranty changed,
    or the condition made worse. Filling in a value that was empty is not sensitive."""
    found: list[str] = []
    for key, label in SENSITIVE_FIELDS.items():
        if key not in data:
            continue
        current = getattr(asset, key)
        if current is not None and data[key] != current:
            found.append(label)
    if "condition" in data and condition_worsened(asset.condition, data["condition"]):
        found.append("condition made worse")
    return found


SPEC_FIELDS = (
    "processor",
    "generation",
    "ram",
    "ram_type",
    "storage",
    "storage_type",
    "gpu",
    "gpu_memory",
    "operating_system",
    "screen_size",
    "resolution",
    "panel_type",
    "ports",
    "connection_type",
    "storage_capacity",
    "interface",
    "cable_type",
    "length",
    "connector",
    "other_details",
)


def persist_asset_edit(db: Session, asset_id: int, body: AssetUpdate, performed_by: str) -> Asset:
    # Locked so an edit cannot race a dump or another edit of the same asset.
    asset = db.query(Asset).filter(Asset.id == asset_id).with_for_update().first()
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found")
    if asset.status == "DUMPED":
        raise HTTPException(status_code=400, detail="Cannot edit a dumped asset")

    data = body.model_dump(exclude_unset=True)
    specs = data.pop("specifications", None)
    reason = (data.pop("change_reason", None) or "").strip()
    if "serial_number" in data:
        serial = (data["serial_number"] or "").strip() or None
        # A stock-count asset may stay without a serial until it is known,
        # but a recorded serial is never cleared.
        if serial is None and asset.serial_number is not None:
            raise HTTPException(status_code=400, detail="Serial number is required")
        data["serial_number"] = serial
        exists = serial is not None and (
            db.query(Asset)
            .filter(Asset.serial_number == serial, Asset.id != asset_id)
            .first()
        )
        if exists:
            raise HTTPException(status_code=400, detail="Serial number already exists")
    if "vendor_id" in data:
        require_purchasable_vendor(db, data["vendor_id"], current_vendor_id=asset.vendor_id)
    for key in ("brand", "model"):
        if key in data:
            value = (data[key] or "").strip()
            if not value:
                raise HTTPException(status_code=400, detail=f"{key.replace('_', ' ').title()} is required")
            data[key] = value
    for key in ("location", "notes"):
        if key in data and isinstance(data[key], str):
            data[key] = data[key].strip() or None
    if data.get("location"):
        data["location"] = canonical_location(db, data["location"])
    holder = holder_place(people_for_assignment(open_assignment(db, asset.id)))
    if holder:
        data["location"] = holder

    sensitive = sensitive_changes(asset, data)
    if sensitive and not reason:
        raise HTTPException(
            status_code=400,
            detail=f"{REASON_REQUIRED} ({', '.join(sensitive)}).",
        )
    set_reason(db, reason)

    changed: list[str] = []
    for key in ASSET_FIELDS:
        if key not in data:
            continue
        value = data[key]
        if getattr(asset, key) != value:
            changed.append(key.replace("_", " "))
        setattr(asset, key, value)

    if "purchase_date" in data or "warranty_months" in data:
        previous_expiry = asset.warranty_expiry_date
        apply_warranty(asset)
        if asset.warranty_expiry_date != previous_expiry and "warranty months" not in changed:
            changed.append("warranty expiry")

    if specs is not None:
        spec_data = {key: specs.get(key) for key in SPEC_FIELDS if key in specs}
        spec = asset.specification
        if spec is None:
            spec = AssetSpecification(asset_id=asset.id, **spec_data)
            db.add(spec)
            asset.specification = spec
        else:
            for key, value in spec_data.items():
                setattr(spec, key, value)
        if "other_details" in spec_data:
            flag_modified(spec, "other_details")
        changed.append("specifications")

    if changed:
        asset.updated_at = datetime.now(timezone.utc)
        description = "Updated " + ", ".join(dict.fromkeys(changed))
        if reason:
            description += f". Reason: {reason}"
        append_history(
            db,
            asset_id=asset.id,
            action="UPDATED",
            description=description,
            performed_by=performed_by,
            metadata={"reason": reason} if reason else None,
        )

    db.flush()
    db.commit()
    db.refresh(asset)
    if asset.specification is not None:
        db.refresh(asset.specification)
    return asset
