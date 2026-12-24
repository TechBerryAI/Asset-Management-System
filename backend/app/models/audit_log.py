"""Permanent audit trail: who changed what, when, old -> new value, and why.

Rows are append-only for ordinary SQL. The database refuses UPDATE and DELETE
on this table (trigger trg_audit_log_no_update / trg_audit_log_no_delete), and
the API has no endpoint that edits or removes a row. A database owner can still
TRUNCATE the table or disable the triggers: row triggers do not run for
TRUNCATE, and a superuser can bypass them. There is no purge job. The selected
retention period is five years; deleting or archiving rows still needs an
approved operational policy. There is no foreign key to the records a row
describes, so the trail outlives a record deleted by mistake.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DDL, BigInteger, CheckConstraint, DateTime, Index, Integer, String, Text, event, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base

AUDIT_SOURCES = ("web", "system", "tasqberry", "email", "legacy")


class AuditLog(Base):
    __tablename__ = "audit_log"
    __table_args__ = (
        Index("ix_audit_log_asset_created", "asset_id", "created_at"),
        Index("ix_audit_log_entity", "entity_type", "entity_id"),
        CheckConstraint(
            "source IN ('web', 'system', 'tasqberry', 'email', 'legacy')", name="ck_audit_log_source"
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    # Server time, stored in UTC (timestamptz). Screens show it in IST.
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )
    # asset, assignment, repair, vendor, employee, software, inspection, email, approval, ticket, invoice
    entity_type: Mapped[str] = mapped_column(String(30), nullable=False)
    entity_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Set whenever the change concerns one asset, so the asset's History tab can find it.
    asset_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    action: Mapped[str] = mapped_column(String(60), nullable=False, index=True)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    # [{"entity": "asset", "field": "condition", "old": "Good", "new": "Damaged"}, ...]
    changes: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    details: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    actor_user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    actor_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    actor_email: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    source: Mapped[str] = mapped_column(String(20), nullable=False, default="web", server_default="web")
    reference_no: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    file_ids: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    # asset_history:<id> or software_history:<id> for rows copied from the old timelines.
    legacy_ref: Mapped[str | None] = mapped_column(String(60), nullable=True, unique=True)


AUDIT_LOG_FUNCTION_SQL = """
CREATE OR REPLACE FUNCTION prevent_audit_log_mutation()
RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION 'audit_log is append-only: rows cannot be changed or deleted';
END;
$$ LANGUAGE plpgsql
"""
AUDIT_LOG_TRIGGERS_SQL = (
    "CREATE TRIGGER trg_audit_log_no_update BEFORE UPDATE ON audit_log "
    "FOR EACH ROW EXECUTE PROCEDURE prevent_audit_log_mutation()",
    "CREATE TRIGGER trg_audit_log_no_delete BEFORE DELETE ON audit_log "
    "FOR EACH ROW EXECUTE PROCEDURE prevent_audit_log_mutation()",
)

# Tests build tables from the models, so the guard is attached to the table itself too.
event.listen(AuditLog.__table__, "after_create", DDL(AUDIT_LOG_FUNCTION_SQL))
for _statement in AUDIT_LOG_TRIGGERS_SQL:
    event.listen(AuditLog.__table__, "after_create", DDL(_statement))
