from datetime import date
from typing import Any

from sqlalchemy.orm import Session

from app.core.actor import current_actor_email
from app.models.asset import AssetHistory
from app.services.audit_trail import log_event


def append_history(
    db: Session,
    *,
    asset_id: int,
    action: str,
    description: str,
    performed_by: str | None = None,
    from_employee_id: int | None = None,
    to_employee_id: int | None = None,
    event_date: date | None = None,
    metadata: dict[str, Any] | None = None,
    audit_scope: tuple[str, int | None] | None = None,
) -> AssetHistory:
    entry = AssetHistory(
        asset_id=asset_id,
        action=action,
        description=description,
        performed_by=performed_by,
        # The signed-in account of this request; None for System work such as the daily job.
        actor_email=current_actor_email(),
        from_employee_id=from_employee_id,
        to_employee_id=to_employee_id,
        event_date=event_date,
        metadata_json=metadata,
    )
    db.add(entry)
    # The same action, with the field changes it made, goes to the permanent audit trail.
    log_event(
        db,
        action,
        entity_type="asset",
        entity_id=asset_id,
        asset_id=asset_id,
        summary=description,
        details=metadata,
        performed_by=performed_by,
        reason=(metadata or {}).get("reason") if isinstance(metadata, dict) else None,
        scope=audit_scope,
    )
    return entry
