"""Shared file store and condition inspections (plan item 5).

files keeps photos, invoices and quotes behind one interface. Bytes live in
PostgreSQL today (storage_key "db:<uuid>"); a later move to cloud storage changes
app.services.file_store only. Inspection photos are never deleted, and no stored
file's bytes or checksum can be changed (trigger trg_files_guard).

asset_inspections records a condition check with photos at a stage of the asset's
life. Rows cannot be deleted. The only change allowed is linking a new inspection
to the return or repair it was taken for, once (trigger trg_asset_inspections_guard).
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    DDL,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    event,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base

INSPECTION_STAGES = ("ISSUE", "RETURN", "REPAIR_DISPATCH", "REPAIR_RECEIVED", "DISPOSAL")
# Older checks may hold "Minor wear", so the database still allows it.
OVERALL_CONDITIONS = ("Good", "Minor wear", "Damaged", "Beyond repair")
# What a new check can record.
ACCEPTED_CONDITIONS = ("Good", "Damaged", "Beyond repair")


class StoredFile(Base):
    __tablename__ = "files"
    __table_args__ = (Index("ix_files_entity", "entity_type", "entity_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # inspection, invoice_import, quote, email ... and the record's id once it exists.
    entity_type: Mapped[str] = mapped_column(String(30), nullable=False)
    entity_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # A short name for the slot the file fills, e.g. "Front" or "Screen on".
    label: Mapped[str | None] = mapped_column(String(60), nullable=True)
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(String(100), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    # SHA-256 of the stored bytes: recomputing it proves the file was not changed.
    checksum_sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    storage_key: Mapped[str] = mapped_column(String(120), nullable=False, unique=True)
    width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    file_data: Mapped[bytes] = mapped_column(LargeBinary, nullable=False, deferred=True)
    thumbnail_data: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True, deferred=True)
    uploaded_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    uploaded_by_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Server time, never a time sent by the browser.
    uploaded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class AssetInspection(Base):
    __tablename__ = "asset_inspections"
    __table_args__ = (
        Index("ix_asset_inspections_asset_time", "asset_id", "inspected_at"),
        CheckConstraint(
            "stage IN ('ISSUE', 'RETURN', 'REPAIR_DISPATCH', 'REPAIR_RECEIVED', 'DISPOSAL')",
            name="ck_asset_inspections_stage",
        ),
        CheckConstraint(
            "overall_condition IN ('Good', 'Minor wear', 'Damaged', 'Beyond repair')",
            name="ck_asset_inspections_condition",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    asset_id: Mapped[int] = mapped_column(ForeignKey("assets.id"), nullable=False, index=True)
    stage: Mapped[str] = mapped_column(String(30), nullable=False)
    # return / repair / assignment / dump: what the check was used for, set once.
    related_type: Mapped[str | None] = mapped_column(String(20), nullable=True)
    related_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    checklist: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict, server_default="{}")
    overall_condition: Mapped[str] = mapped_column(String(30), nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"), nullable=True)
    photo_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    inspected_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    inspected_by_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    inspected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    asset = relationship("Asset")
    employee = relationship("Employee")


class AppSetting(Base):
    """Admin-editable settings that are not secrets (rules, SMTP host, chains ...)."""

    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    value: Mapped[dict] = mapped_column(JSONB, nullable=False)
    updated_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


FILES_GUARD_SQL = """
CREATE OR REPLACE FUNCTION guard_files()
RETURNS TRIGGER AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF OLD.entity_type = 'inspection' THEN
            RAISE EXCEPTION 'inspection photos are never deleted';
        END IF;
        RETURN OLD;
    END IF;
    IF NEW.file_data IS DISTINCT FROM OLD.file_data
       OR NEW.checksum_sha256 IS DISTINCT FROM OLD.checksum_sha256
       OR NEW.storage_key IS DISTINCT FROM OLD.storage_key THEN
        RAISE EXCEPTION 'a stored file cannot be changed; upload a new one';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql
"""

INSPECTIONS_GUARD_SQL = """
CREATE OR REPLACE FUNCTION guard_asset_inspections()
RETURNS TRIGGER AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'asset inspections are never deleted';
    END IF;
    IF OLD.related_id IS NOT NULL
       OR NEW.asset_id IS DISTINCT FROM OLD.asset_id
       OR NEW.stage IS DISTINCT FROM OLD.stage
       OR NEW.checklist IS DISTINCT FROM OLD.checklist
       OR NEW.overall_condition IS DISTINCT FROM OLD.overall_condition
       OR NEW.notes IS DISTINCT FROM OLD.notes
       OR NEW.employee_id IS DISTINCT FROM OLD.employee_id
       OR NEW.photo_count IS DISTINCT FROM OLD.photo_count
       OR NEW.inspected_by IS DISTINCT FROM OLD.inspected_by
       OR NEW.inspected_by_email IS DISTINCT FROM OLD.inspected_by_email
       OR NEW.inspected_at IS DISTINCT FROM OLD.inspected_at THEN
        RAISE EXCEPTION 'an inspection cannot be changed; record a new one';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql
"""

GUARD_TRIGGERS = {
    "files": (
        "CREATE TRIGGER trg_files_guard BEFORE UPDATE OR DELETE ON files "
        "FOR EACH ROW EXECUTE PROCEDURE guard_files()"
    ),
    "asset_inspections": (
        "CREATE TRIGGER trg_asset_inspections_guard BEFORE UPDATE OR DELETE ON asset_inspections "
        "FOR EACH ROW EXECUTE PROCEDURE guard_asset_inspections()"
    ),
}

event.listen(StoredFile.__table__, "after_create", DDL(FILES_GUARD_SQL))
event.listen(StoredFile.__table__, "after_create", DDL(GUARD_TRIGGERS["files"]))
event.listen(AssetInspection.__table__, "after_create", DDL(INSPECTIONS_GUARD_SQL))
event.listen(AssetInspection.__table__, "after_create", DDL(GUARD_TRIGGERS["asset_inspections"]))
