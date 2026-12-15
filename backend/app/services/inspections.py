"""Photo proof of condition (plan item 5).

A condition check with photos is recorded first (record_inspection), then the
return or repair-dispatch that needs it names its id. require_inspection() refuses
the action when the stage's rule asks for photos and none (or too few) were taken.

Photo evidence belongs to the IT Admin department only: taking a check, seeing one, attaching
one to an action and overriding the rule are all refused for anyone else, whatever the request
says. An IT Admin who genuinely cannot provide the photos may override the rule with a reason;
that is recorded as an override in the asset's audit trail and never as photos.
"""

from __future__ import annotations

import copy
import json
from dataclasses import dataclass
from datetime import date, timedelta, timezone
from typing import Any

from fastapi import HTTPException, UploadFile
from sqlalchemy.orm import Session, joinedload

from app.core.access import (
    FORBIDDEN_IT_ADMIN,
    FORBIDDEN_PHOTO_RULES,
    can_handle_photo_evidence,
    can_manage_photo_rules,
)
from app.models.asset import Asset, AssetAssignment
from app.models.files import ACCEPTED_CONDITIONS, INSPECTION_STAGES, AssetInspection, StoredFile
from app.models.user import User
from app.services.app_settings import get_setting, put_setting
from app.services.audit_trail import log_event
from app.services.file_store import check_photo_upload, store_photo
from app.services.history import append_history

SETTING_KEY = "inspection_rules"
IST = timezone(timedelta(hours=5, minutes=30))
COMPUTER_CODES = frozenset({"LAPTOP", "DESKTOP"})
MAX_PHOTOS = 12
CHECK_VALUES = ("OK", "ISSUE", "NA")

STAGE_LABELS = {
    "ISSUE": "Issue to employee",
    "RETURN": "Return by employee",
    "REPAIR_DISPATCH": "Sent for repair",
    "REPAIR_RECEIVED": "Received back from repair",
    "DISPOSAL": "Disposal",
}

# Example values from the plan. IT can change them in Settings -> Condition checks.
DEFAULT_RULES: dict[str, Any] = {
    # all: every asset; tracked: asset types with lifecycle tracking (not consumables);
    # computers: laptops and desktops only.
    "applies_to": "tracked",
    # Tracked non-computer items (mouse, monitor, ...) need at most this many photos.
    "other_types_min_photos": 1,
    "stages": {
        "RETURN": {"required": True, "min_photos": 3},
        "REPAIR_DISPATCH": {"required": True, "min_photos": 3},
        "REPAIR_RECEIVED": {"required": False, "min_photos": 3},
        "ISSUE": {"required": False, "min_photos": 3},
        "DISPOSAL": {"required": False, "min_photos": 2},
    },
}

CHECKLISTS: dict[str, list[tuple[str, str]]] = {
    "computer": [
        ("screen", "Screen"),
        ("keyboard_touchpad", "Keyboard and touchpad"),
        ("body_hinges", "Body and hinges"),
        ("ports", "Ports"),
        ("battery_charger", "Battery and charger"),
        ("accessories", "Accessories returned"),
    ],
    "default": [
        ("body", "Body and casing"),
        ("working", "Powers on and works"),
        ("accessories", "Cables and accessories"),
    ],
}
PHOTO_SLOTS: dict[str, list[str]] = {
    "computer": ["Front", "Back", "Screen on", "Keyboard", "Charger"],
    "default": ["Front", "Back", "Serial label", "Other"],
}


def get_rules(db: Session) -> dict[str, Any]:
    return get_setting(db, SETTING_KEY, DEFAULT_RULES)


def save_rules(db: Session, value: dict[str, Any], updated_by: str, actor: User | None = None) -> dict[str, Any]:
    """Store the photo rules. Only an active Admin or IT Admin (the signed-in account, read by the server) may.

    The route checks this too; it is repeated here so no other caller can change the rules without it.
    Changing the rules is not photo evidence: that stays IT Admin only.
    """
    if not can_manage_photo_rules(actor):
        raise HTTPException(status_code=403, detail=FORBIDDEN_PHOTO_RULES)
    rules = copy.deepcopy(DEFAULT_RULES)
    applies = value.get("applies_to", rules["applies_to"])
    if applies not in ("all", "tracked", "computers"):
        raise HTTPException(status_code=400, detail="applies_to must be all, tracked or computers")
    rules["applies_to"] = applies
    rules["other_types_min_photos"] = _photos(value.get("other_types_min_photos", 1), "Other items' photos")
    for stage in INSPECTION_STAGES:
        given = (value.get("stages") or {}).get(stage) or {}
        rules["stages"][stage] = {
            "required": bool(given.get("required", rules["stages"][stage]["required"])),
            "min_photos": _photos(given.get("min_photos", rules["stages"][stage]["min_photos"]), STAGE_LABELS[stage]),
        }
    put_setting(db, SETTING_KEY, rules, updated_by)
    log_event(db, "SETTINGS_CHANGED", entity_type="setting", scope=("setting", None), summary="Changed condition-check rules", performed_by=updated_by)
    db.commit()
    return rules


def _photos(value: Any, label: str) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=f"{label}: minimum photos must be a number") from exc
    if not 0 <= number <= MAX_PHOTOS:
        raise HTTPException(status_code=400, detail=f"{label}: minimum photos must be 0 to {MAX_PHOTOS}")
    return number


def kind_of(asset: Asset) -> str:
    code = (asset.asset_type.code if asset.asset_type else "").upper()
    return "computer" if code in COMPUTER_CODES else "default"


def rule_for(db: Session, asset: Asset, stage: str) -> dict[str, Any]:
    rules = get_rules(db)
    stage_rule = rules["stages"].get(stage, {"required": False, "min_photos": 0})
    kind = kind_of(asset)
    applies_to = rules.get("applies_to", "tracked")
    if applies_to == "all":
        applies = True
    elif applies_to == "computers":
        applies = kind == "computer"
    else:
        applies = bool(asset.asset_type.track_lifecycle) if asset.asset_type else True
    min_photos = int(stage_rule.get("min_photos", 0))
    if kind != "computer":
        min_photos = min(min_photos, int(rules.get("other_types_min_photos", 1)))
    return {
        "stage": stage,
        "label": STAGE_LABELS.get(stage, stage),
        "required": bool(stage_rule.get("required")) and applies,
        "min_photos": min_photos if applies else 0,
        "applies": applies,
    }


def template(db: Session, asset: Asset, stage: str) -> dict[str, Any]:
    kind = kind_of(asset)
    previous = latest_inspection(db, asset.id)
    return {
        "asset_id": asset.id,
        "asset_code": asset.asset_code,
        "kind": kind,
        "rule": rule_for(db, asset, stage),
        # The condition check is photos plus one overall condition; no checklist is asked for.
        "checklist": [],
        "check_values": list(CHECK_VALUES),
        "overall_conditions": list(ACCEPTED_CONDITIONS),
        "photo_slots": PHOTO_SLOTS[kind],
        "previous_inspection_id": previous.id if previous else None,
    }


def latest_inspection(db: Session, asset_id: int, before_id: int | None = None) -> AssetInspection | None:
    query = db.query(AssetInspection).filter(AssetInspection.asset_id == asset_id)
    if before_id is not None:
        query = query.filter(AssetInspection.id < before_id)
    return query.order_by(AssetInspection.inspected_at.desc(), AssetInspection.id.desc()).first()


def _parse_checklist(raw: str | dict | None, kind: str) -> dict[str, str]:
    if raw is None or raw == "":
        data: dict = {}
    elif isinstance(raw, dict):
        data = raw
    else:
        try:
            data = json.loads(raw)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="Checklist is not valid") from exc
        if not isinstance(data, dict):
            raise HTTPException(status_code=400, detail="Checklist is not valid")
    # A checklist is optional now. Answers that are sent are still checked.
    out: dict[str, str] = {}
    for key, _label in CHECKLISTS[kind]:
        if key not in data:
            continue
        value = str(data.get(key, "")).strip().upper()
        if value not in CHECK_VALUES:
            raise HTTPException(status_code=400, detail="Checklist answers must be OK, ISSUE or NA")
        out[key] = value
    return out


def record_inspection(
    db: Session,
    *,
    asset_id: int,
    stage: str,
    overall_condition: str,
    checklist: str | dict | None,
    notes: str | None,
    employee_id: int | None,
    photos: list[UploadFile],
    labels: list[str],
    actor_name: str,
    actor_email: str | None,
) -> AssetInspection:
    asset = db.query(Asset).options(joinedload(Asset.asset_type)).filter(Asset.id == asset_id).first()
    if asset is None:
        raise HTTPException(status_code=404, detail="Asset not found")
    if stage not in INSPECTION_STAGES:
        raise HTTPException(status_code=400, detail="Unknown inspection stage")
    if asset.status == "DUMPED":
        raise HTTPException(status_code=400, detail="A dumped asset cannot be inspected")
    if overall_condition not in ACCEPTED_CONDITIONS:
        raise HTTPException(status_code=400, detail="Overall condition must be Good, Damaged or Beyond repair")
    kind = kind_of(asset)
    items = _parse_checklist(checklist, kind)
    rule = rule_for(db, asset, stage)
    photos = [p for p in photos if p is not None and (p.filename or "")]
    if len(photos) > MAX_PHOTOS:
        raise HTTPException(status_code=400, detail=f"At most {MAX_PHOTOS} photos per check")
    if len(photos) < rule["min_photos"]:
        raise HTTPException(
            status_code=400,
            detail=f"{rule['label']} needs at least {rule['min_photos']} photo(s); {len(photos)} attached.",
        )
    # Every photo is checked and converted before anything is saved.
    prepared = [check_photo_upload(photo) for photo in photos]
    if employee_id is None and stage == "RETURN":
        open_asn = (
            db.query(AssetAssignment)
            .filter(AssetAssignment.asset_id == asset.id, AssetAssignment.returned_date.is_(None))
            .first()
        )
        employee_id = open_asn.employee_id if open_asn else None

    inspection = AssetInspection(
        asset_id=asset.id,
        stage=stage,
        checklist=items,
        overall_condition=overall_condition,
        notes=(notes or "").strip() or None,
        employee_id=employee_id,
        photo_count=len(prepared),
        inspected_by=actor_name,
        inspected_by_email=actor_email,
    )
    db.add(inspection)
    db.flush()
    stored: list[StoredFile] = []
    for index, photo in enumerate(prepared):
        label = labels[index] if index < len(labels) else None
        stored.append(
            store_photo(
                db,
                photo,
                entity_type="inspection",
                entity_id=inspection.id,
                label=label,
                uploaded_by=actor_name,
                uploaded_by_email=actor_email,
            )
        )
    db.flush()
    issues = [label for key, label in CHECKLISTS[kind] if items.get(key) == "ISSUE"]
    summary = f"{STAGE_LABELS[stage]} condition check: {overall_condition}, {len(stored)} photo(s)"
    if issues:
        summary += ". Issues: " + ", ".join(issues)
    log_event(
        db,
        "INSPECTION_RECORDED",
        entity_type="inspection",
        entity_id=inspection.id,
        asset_id=asset.id,
        summary=summary,
        file_ids=[f.id for f in stored],
        performed_by=actor_name,
        details={"stage": stage, "overall_condition": overall_condition, "checklist": items},
    )
    db.commit()
    db.refresh(inspection)
    return inspection


@dataclass
class PhotoGate:
    """How the photo rule of one action was met: with a condition check, an override, or not needed."""

    asset: Asset
    stage: str
    actor: User | None
    inspection: AssetInspection | None = None
    override_reason: str | None = None

    @property
    def active(self) -> bool:
        return self.inspection is not None or self.override_reason is not None


NEEDS_IT_ADMIN = (
    "This step needs photo evidence, and only an Admin or IT Admin can provide it. "
    "Ask an Admin or IT Admin to complete this step."
)


def require_inspection(
    db: Session,
    *,
    asset: Asset,
    stage: str,
    inspection_id: int | None,
    since: date | None = None,
    actor: User | None = None,
    override_reason: str | None = None,
) -> PhotoGate:
    """What this action relies on for its photo rule, or a refusal.

    The check must be for this asset and stage, not already used by another action,
    taken on or after `since`, and have the photos the rule asks for. An Admin or IT Admin may
    instead give a reason for not providing them (override). `actor` is the signed-in account,
    read by the server; without one nothing is allowed through.
    """
    rule = rule_for(db, asset, stage)
    gate = PhotoGate(asset=asset, stage=stage, actor=actor)
    allowed = can_handle_photo_evidence(actor)
    overriding = override_reason is not None
    reason = (override_reason or "").strip()
    if (inspection_id is not None or overriding) and not allowed:
        raise HTTPException(status_code=403, detail=FORBIDDEN_IT_ADMIN)
    if inspection_id is None:
        if overriding:
            if not rule["required"]:
                raise HTTPException(
                    status_code=400,
                    detail=f"Photos are not required for this step ({rule['label'].lower()}), so there is nothing to override.",
                )
            if not reason:
                raise HTTPException(status_code=400, detail="Enter the reason the photos cannot be provided.")
            gate.override_reason = reason
            return gate
        if rule["required"]:
            if not allowed:
                raise HTTPException(status_code=403, detail=NEEDS_IT_ADMIN)
            raise HTTPException(
                status_code=400,
                detail=(
                    f"A condition check with photos is required before saving this "
                    f"({rule['label'].lower()}, at least {rule['min_photos']} photo(s)). "
                    "If the photos cannot be provided, override the requirement with a reason."
                ),
            )
        return gate
    if overriding:
        raise HTTPException(
            status_code=400, detail="Attach the condition check or override the photo requirement, not both."
        )
    inspection = (
        db.query(AssetInspection).filter(AssetInspection.id == inspection_id).with_for_update().first()
    )
    if inspection is None or inspection.asset_id != asset.id:
        raise HTTPException(status_code=400, detail="That condition check is not for this asset")
    if inspection.stage != stage:
        raise HTTPException(
            status_code=400,
            detail=f"That condition check was taken for '{STAGE_LABELS.get(inspection.stage)}', not '{rule['label']}'",
        )
    if inspection.related_id is not None:
        raise HTTPException(status_code=400, detail="That condition check was already used. Take a new one.")
    if since is not None and inspection.inspected_at.astimezone(IST).date() < since:
        raise HTTPException(status_code=400, detail="That condition check is older than this action. Take a new one.")
    if inspection.photo_count < rule["min_photos"]:
        raise HTTPException(
            status_code=400, detail=f"That condition check has too few photos (needs {rule['min_photos']})."
        )
    gate.inspection = inspection
    return gate


def link_inspection(db: Session, gate: PhotoGate, related_type: str, related_id: int) -> None:
    """Tie what the rule was met with to the action it was for.

    A check is linked to the action. An override is written to the asset's audit trail as a row of
    its own: who, which asset, which stage, when (the row's time) and why. No photo record is made,
    so an overridden stage never looks like it has photographs.
    """
    if gate.inspection is not None:
        gate.inspection.related_type = related_type
        gate.inspection.related_id = related_id
    if gate.override_reason is None:
        return
    asset, actor = gate.asset, gate.actor
    label = STAGE_LABELS.get(gate.stage, gate.stage)
    append_history(
        db,
        asset_id=asset.id,
        action="PHOTO_OVERRIDE",
        description=f"Photo requirement overridden ({label}): {gate.override_reason}",
        performed_by=actor.full_name if actor else None,
        metadata={
            "stage": gate.stage,
            "stage_label": label,
            "reason": gate.override_reason,
            "asset_code": asset.asset_code,
            "overridden_by_user_id": actor.id if actor else None,
            "overridden_by": actor.full_name if actor else None,
            "overridden_by_email": actor.email if actor else None,
            "related_type": related_type,
            "related_id": related_id,
            "photos_provided": 0,
        },
        audit_scope=("asset_override", asset.id),
    )


def photos_for(db: Session, inspection_ids: list[int]) -> dict[int, list[StoredFile]]:
    if not inspection_ids:
        return {}
    rows = (
        db.query(StoredFile)
        .filter(StoredFile.entity_type == "inspection", StoredFile.entity_id.in_(inspection_ids))
        .order_by(StoredFile.id)
        .all()
    )
    out: dict[int, list[StoredFile]] = {}
    for row in rows:
        out.setdefault(row.entity_id, []).append(row)
    return out
