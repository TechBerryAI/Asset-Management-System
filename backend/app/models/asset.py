from datetime import date, datetime
from decimal import Decimal

from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class AssetType(Base):
    __tablename__ = "asset_types"
    __table_args__ = (
        CheckConstraint(
            "useful_life_years IS NULL OR useful_life_years > 0",
            name="ck_asset_types_useful_life",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    code: Mapped[str] = mapped_column(String(20), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)
    useful_life_years: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    # False for consumables: age, expected life and current value are not assessed.
    track_lifecycle: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    assets = relationship("Asset", back_populates="asset_type")


class Asset(Base):
    __tablename__ = "assets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    asset_code: Mapped[str] = mapped_column(String(50), unique=True, nullable=False, index=True)
    asset_type_id: Mapped[int] = mapped_column(ForeignKey("asset_types.id"), nullable=False)
    vendor_id: Mapped[int | None] = mapped_column(ForeignKey("vendors.id"), nullable=True)
    brand: Mapped[str] = mapped_column(String(100), nullable=False)
    model: Mapped[str] = mapped_column(String(100), nullable=False)
    # Empty only for assets added from a stock count, until the serial is recorded.
    serial_number: Mapped[str | None] = mapped_column(String(100), unique=True, nullable=True, index=True)
    purchase_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    purchase_cost: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    received_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    first_active_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    in_service_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    manufacturing_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    location: Mapped[str | None] = mapped_column(String(100), nullable=True)
    # True when this asset is kept in the server room and listed in the Servers section.
    in_server_room: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    # True when a server-room asset is currently in use; ignored when not in the server room.
    server_room_in_use: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    status: Mapped[str] = mapped_column(String(50), nullable=False, default="AVAILABLE", index=True)
    condition: Mapped[str] = mapped_column(String(50), nullable=False, default="New", server_default="New")
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    warranty_months: Mapped[int | None] = mapped_column(Integer, nullable=True)
    warranty_expiry_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    dumped_at: Mapped[date | None] = mapped_column(Date, nullable=True)
    dump_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    lost_at: Mapped[date | None] = mapped_column(Date, nullable=True)
    lost_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Last recorded health level, used only to detect changes for the history timeline.
    health_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    asset_type = relationship("AssetType", back_populates="assets")
    vendor = relationship("Vendor", back_populates="assets")
    specification = relationship(
        "AssetSpecification", back_populates="asset", uselist=False, cascade="all, delete-orphan"
    )
    assignments = relationship("AssetAssignment", back_populates="asset")
    returns = relationship("AssetReturn", back_populates="asset")
    repairs = relationship("AssetRepair", back_populates="asset")
    attachments = relationship(
        "AssetAttachment",
        back_populates="asset",
        cascade="all, delete-orphan",
        order_by="AssetAttachment.created_at",
    )
    history = relationship(
        "AssetHistory", back_populates="asset", order_by="[AssetHistory.created_at, AssetHistory.id]"
    )


class AssetAttachment(Base):
    __tablename__ = "asset_attachments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    asset_id: Mapped[int] = mapped_column(ForeignKey("assets.id", ondelete="CASCADE"), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    stored_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(String(100), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    file_data: Mapped[bytes] = mapped_column(LargeBinary, nullable=False, deferred=True)
    uploaded_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    asset = relationship("Asset", back_populates="attachments")


class AssetSpecification(Base):
    __tablename__ = "asset_specifications"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    asset_id: Mapped[int] = mapped_column(ForeignKey("assets.id"), unique=True, nullable=False)
    processor: Mapped[str | None] = mapped_column(String(100), nullable=True)
    generation: Mapped[str | None] = mapped_column(String(50), nullable=True)
    ram: Mapped[str | None] = mapped_column(String(50), nullable=True)
    ram_type: Mapped[str | None] = mapped_column(String(50), nullable=True)
    storage: Mapped[str | None] = mapped_column(String(50), nullable=True)
    storage_type: Mapped[str | None] = mapped_column(String(50), nullable=True)
    gpu: Mapped[str | None] = mapped_column(String(100), nullable=True)
    gpu_memory: Mapped[str | None] = mapped_column(String(50), nullable=True)
    operating_system: Mapped[str | None] = mapped_column(String(100), nullable=True)
    screen_size: Mapped[str | None] = mapped_column(String(50), nullable=True)
    resolution: Mapped[str | None] = mapped_column(String(50), nullable=True)
    panel_type: Mapped[str | None] = mapped_column(String(50), nullable=True)
    ports: Mapped[str | None] = mapped_column(String(255), nullable=True)
    connection_type: Mapped[str | None] = mapped_column(String(50), nullable=True)
    storage_capacity: Mapped[str | None] = mapped_column(String(50), nullable=True)
    interface: Mapped[str | None] = mapped_column(String(50), nullable=True)
    cable_type: Mapped[str | None] = mapped_column(String(50), nullable=True)
    length: Mapped[str | None] = mapped_column(String(50), nullable=True)
    connector: Mapped[str | None] = mapped_column(String(100), nullable=True)
    other_details: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    asset = relationship("Asset", back_populates="specification")


class AssetAssignment(Base):
    __tablename__ = "asset_assignments"
    # Same rule as schema.sql: an asset has at most one open assignment. The database
    # enforces it even when two people assign the same asset at the same moment.
    __table_args__ = (
        Index(
            "uq_asset_assignments_one_active",
            "asset_id",
            unique=True,
            postgresql_where=text("returned_date IS NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    assignment_code: Mapped[str] = mapped_column(String(50), unique=True, nullable=False, index=True)
    asset_id: Mapped[int] = mapped_column(ForeignKey("assets.id"), nullable=False, index=True)
    assignment_kind: Mapped[str] = mapped_column(
        String(20), nullable=False, default="employee", server_default="employee"
    )
    employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"), nullable=True, index=True)
    team_department: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)
    assigned_date: Mapped[date] = mapped_column(Date, nullable=False)
    returned_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    assigned_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    condition: Mapped[str | None] = mapped_column(String(50), nullable=True)
    remarks: Mapped[str | None] = mapped_column(Text, nullable=True)
    # What was handed out with the asset, e.g. {"charger": true, "bag": false, "mouse": true}.
    accessories: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    asset = relationship("Asset", back_populates="assignments")
    employee = relationship("Employee", back_populates="assignments")
    members = relationship("AssignmentMember", back_populates="assignment", cascade="all, delete-orphan")


class AssignmentMember(Base):
    __tablename__ = "assignment_members"
    __table_args__ = (UniqueConstraint("assignment_id", "employee_id", name="uq_assignment_members"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    assignment_id: Mapped[int] = mapped_column(ForeignKey("asset_assignments.id"), nullable=False, index=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    assignment = relationship("AssetAssignment", back_populates="members")
    employee = relationship("Employee")


class AssetReturn(Base):
    __tablename__ = "asset_returns"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    asset_id: Mapped[int] = mapped_column(ForeignKey("assets.id"), nullable=False, index=True)
    employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"), nullable=True)
    assignment_id: Mapped[int | None] = mapped_column(ForeignKey("asset_assignments.id"), nullable=True)
    return_date: Mapped[date] = mapped_column(Date, nullable=False)
    condition: Mapped[str | None] = mapped_column(String(50), nullable=True)
    accessories: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    remarks: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    asset = relationship("Asset", back_populates="returns")
    employee = relationship("Employee")
    assignment = relationship("AssetAssignment")


class AssetRepair(Base):
    __tablename__ = "asset_repairs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    asset_id: Mapped[int] = mapped_column(ForeignKey("assets.id"), nullable=False, index=True)
    repair_date: Mapped[date] = mapped_column(Date, nullable=False)
    problem: Mapped[str] = mapped_column(Text, nullable=False)
    repair_vendor: Mapped[str | None] = mapped_column(String(255), nullable=True)
    repair_cost: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    returned_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(String(50), nullable=False, default="In Progress")
    previous_status: Mapped[str | None] = mapped_column(String(50), nullable=True)
    remarks: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    asset = relationship("Asset", back_populates="repairs")


class AssetHistory(Base):
    __tablename__ = "asset_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    asset_id: Mapped[int] = mapped_column(ForeignKey("assets.id"), nullable=False, index=True)
    action: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    from_employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"), nullable=True)
    to_employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"), nullable=True)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    performed_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # The signed-in account behind the entry; performed_by keeps the display name.
    actor_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    event_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    metadata_json: Mapped[dict | None] = mapped_column("metadata", JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )

    asset = relationship("Asset", back_populates="history")
    from_employee = relationship("Employee", foreign_keys=[from_employee_id])
    to_employee = relationship("Employee", foreign_keys=[to_employee_id])
