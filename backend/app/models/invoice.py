"""Invoice PDF to asset (plan item 6). A person always reviews and approves before any asset exists."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, Date, DateTime, ForeignKey, Index, Integer, Numeric, String, Text, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base

IMPORT_STATUSES = ("READY_FOR_REVIEW", "NEEDS_MANUAL", "DUPLICATE", "REJECTED", "ASSETS_CREATED")


class InvoiceImport(Base):
    __tablename__ = "invoice_imports"
    __table_args__ = (
        CheckConstraint(
            "status IN ('READY_FOR_REVIEW', 'NEEDS_MANUAL', 'DUPLICATE', 'REJECTED', 'ASSETS_CREATED')",
            name="ck_invoice_imports_status",
        ),
        Index("ix_invoice_imports_vendor_invoice", "vendor_id", "invoice_no"),
        Index(
            "uq_invoice_imports_applied",
            "vendor_id",
            func.lower(text("invoice_no")),
            unique=True,
            postgresql_where=text("status = 'ASSETS_CREATED'"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    organization_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    reference_no: Mapped[str | None] = mapped_column(String(40), nullable=True, unique=True)
    file_id: Mapped[int] = mapped_column(ForeignKey("files.id"), nullable=False)
    file_checksum: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    # Values as reviewed (start as extracted). The original extraction stays in `extracted`.
    vendor_id: Mapped[int | None] = mapped_column(ForeignKey("vendors.id"), nullable=True)
    vendor_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    vendor_gstin: Mapped[str | None] = mapped_column(String(20), nullable=True)
    invoice_no: Mapped[str | None] = mapped_column(String(60), nullable=True)
    invoice_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    po_number: Mapped[str | None] = mapped_column(String(60), nullable=True)
    subtotal: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    # The tax lines as printed. Which of them exists depends on the sale: CGST + SGST inside a state, IGST between states.
    cgst: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    sgst: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    igst: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    tax_total: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    grand_total: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="INR", server_default="INR")
    extraction_method: Mapped[str] = mapped_column(String(20), nullable=False, default="none", server_default="none")
    raw_text: Mapped[str | None] = mapped_column(Text, nullable=True, deferred=True)
    extracted: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    confidence: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    issues: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    uploaded_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    uploaded_by_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    reviewed_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    approved_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    rejected_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    items = relationship(
        "InvoiceImportItem", back_populates="invoice", order_by="InvoiceImportItem.line_no", cascade="all, delete-orphan"
    )


class InvoiceImportItem(Base):
    """One unit on the invoice: one row per serial number, so one row becomes one asset."""

    __tablename__ = "invoice_import_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    import_id: Mapped[int] = mapped_column(ForeignKey("invoice_imports.id"), nullable=False, index=True)
    line_no: Mapped[int] = mapped_column(Integer, nullable=False)
    description: Mapped[str | None] = mapped_column(String(500), nullable=True)
    asset_type_id: Mapped[int | None] = mapped_column(ForeignKey("asset_types.id"), nullable=True)
    brand: Mapped[str | None] = mapped_column(String(100), nullable=True)
    model: Mapped[str | None] = mapped_column(String(100), nullable=True)
    serial_number: Mapped[str | None] = mapped_column(String(100), nullable=True)
    unit_price: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    tax_amount: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    warranty_months: Mapped[int | None] = mapped_column(Integer, nullable=True)
    processor: Mapped[str | None] = mapped_column(String(100), nullable=True)
    ram: Mapped[str | None] = mapped_column(String(50), nullable=True)
    storage: Mapped[str | None] = mapped_column(String(50), nullable=True)
    confidence: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    asset_id: Mapped[int | None] = mapped_column(ForeignKey("assets.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    invoice = relationship("InvoiceImport", back_populates="items")
