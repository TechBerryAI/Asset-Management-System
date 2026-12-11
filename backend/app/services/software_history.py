from datetime import date
from typing import Any

from sqlalchemy.orm import Session

from app.core.actor import current_actor_email
from app.models.software import SoftwareHistory
from app.services.audit_trail import log_event


def append_software_history(
    db: Session,
    *,
    product_id: int,
    action: str,
    description: str,
    subscription_id: int | None = None,
    performed_by: str | None = None,
    event_date: date | None = None,
    metadata: dict[str, Any] | None = None,
    field_changes: list[dict[str, Any]] | None = None,
) -> SoftwareHistory:
    entry = SoftwareHistory(
        product_id=product_id,
        subscription_id=subscription_id,
        action=action,
        description=description,
        performed_by=performed_by,
        # The signed-in account of this request; None for System work.
        actor_email=current_actor_email(),
        event_date=event_date,
        metadata_json=metadata,
    )
    db.add(entry)
    log_event(
        db,
        action,
        entity_type="software",
        entity_id=product_id,
        scope=("software", product_id),
        summary=description,
        details=metadata,
        performed_by=performed_by,
        field_changes=field_changes,
    )
    return entry
