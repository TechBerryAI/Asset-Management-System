from datetime import datetime
from typing import Any

from pydantic import BaseModel


class AuditChange(BaseModel):
    entity: str
    id: int | None = None
    field: str
    old: Any = None
    new: Any = None


class AuditRecordOut(BaseModel):
    id: int
    created_at: datetime
    entity_type: str
    entity_id: int | None = None
    asset_id: int | None = None
    asset_code: str | None = None
    action: str
    summary: str | None = None
    changes: list[AuditChange] = []
    reason: str | None = None
    details: dict[str, Any] | None = None
    actor_user_id: int | None = None
    actor_name: str | None = None
    actor_email: str | None = None
    source: str
    reference_no: str | None = None
    file_ids: list[int] = []


class AuditPage(BaseModel):
    items: list[AuditRecordOut]
    total: int
    limit: int
    offset: int


class AssetAuditHistory(BaseModel):
    """One asset's audit rows, newest first, with the server cap made explicit."""

    items: list[AuditRecordOut]
    total: int
    limit: int
    truncated: bool


class AuditFacets(BaseModel):
    actions: list[str]
    entity_types: list[str]
    sources: list[str]
