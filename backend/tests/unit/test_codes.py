"""Unit tests covering code generation helpers used by assets."""

from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy.orm import Session

from app.models.asset import Asset, AssetAssignment, AssetType
from app.models.employee import Employee
from app.services.codes import (
    code_from_type_name,
    next_asset_code,
    next_assignment_code,
    next_employee_code,
    next_vendor_code,
    resolve_or_create_asset_type,
)


@pytest.mark.unit
def test_next_employee_code_increments(db: Session, employee_a):
    code = next_employee_code(db)
    assert code.startswith("EMP")
    assert code == "EMP00002"


@pytest.mark.unit
def test_next_vendor_code_increments(db: Session, vendor_a):
    assert next_vendor_code(db) == "VEN-002"


@pytest.mark.unit
def test_next_asset_code_uses_type_prefix(db: Session, asset_type_laptop: AssetType):
    code = next_asset_code(db, asset_type_laptop)
    assert code == "AST-CPU-00001"


@pytest.mark.unit
def test_laptop_and_desktop_share_one_asset_number_series(db: Session):
    laptop = AssetType(code="LAPTOP", name="Laptop", is_active=True)
    desktop = AssetType(code="DESKTOP", name="Desktop", is_active=True)
    monitor = AssetType(code="MONITOR", name="monitor", is_active=True)
    db.add_all([laptop, desktop, monitor])
    db.commit()

    first = next_asset_code(db, laptop)
    assert first == "AST-LAPTOP-00001"
    db.add(
        Asset(
            asset_code=first,
            asset_type_id=laptop.id,
            brand="Dell",
            model="Latitude",
            status="AVAILABLE",
            condition="New",
        )
    )
    db.commit()

    second = next_asset_code(db, desktop)
    assert second == "AST-DESKTOP-00002"
    db.add(
        Asset(
            asset_code=second,
            asset_type_id=desktop.id,
            brand="Dell",
            model="Optiplex",
            status="AVAILABLE",
            condition="New",
        )
    )
    db.commit()

    assert next_asset_code(db, laptop) == "AST-LAPTOP-00003"
    assert next_asset_code(db, monitor) == "AST-MONITOR-00001"


@pytest.mark.unit
def test_next_asset_code_follows_highest_after_a_delete(
    db: Session, asset_type_laptop: AssetType
):
    db.add_all(
        [
            Asset(
                asset_code="AST-CPU-00001",
                asset_type_id=asset_type_laptop.id,
                brand="Dell",
                model="A",
                status="AVAILABLE",
                condition="New",
            ),
            Asset(
                asset_code="AST-CPU-00003",
                asset_type_id=asset_type_laptop.id,
                brand="Dell",
                model="B",
                status="AVAILABLE",
                condition="New",
            ),
        ]
    )
    db.commit()
    mid = (
        db.query(Asset)
        .filter(Asset.asset_code == "AST-CPU-00001")
        .one()
    )
    db.delete(mid)
    db.commit()
    assert next_asset_code(db, asset_type_laptop) == "AST-CPU-00004"


@pytest.mark.unit
def test_next_assignment_code(db: Session):
    assert next_assignment_code(db) == "ASN-00001"


@pytest.mark.unit
def test_next_assignment_code_does_not_reuse_existing(
    db: Session, available_asset: Asset, laptop_asset: Asset, employee_a: Employee
):
    db.add(
        AssetAssignment(
            assignment_code="ASN-00002",
            asset_id=available_asset.id,
            assignment_kind="employee",
            employee_id=employee_a.id,
            assigned_date=date(2025, 1, 1),
        )
    )
    db.add(
        AssetAssignment(
            assignment_code="ASN-00003",
            asset_id=laptop_asset.id,
            assignment_kind="employee",
            employee_id=employee_a.id,
            assigned_date=date(2025, 1, 2),
        )
    )
    db.commit()
    assert next_assignment_code(db) == "ASN-00004"


@pytest.mark.unit
def test_resolve_or_create_asset_type_creates_new(db: Session):
    created = resolve_or_create_asset_type(db, "Laptop Dock")
    assert created.name == "Laptop Dock"
    assert created.code.startswith("LAPTOP")
    db.commit()

    again = resolve_or_create_asset_type(db, "laptop dock")
    assert again.id == created.id


@pytest.mark.unit
def test_code_from_type_name():
    assert code_from_type_name("Hard Disk") == "HARDDISK"
    assert code_from_type_name("A") == "AX"


@pytest.mark.unit
def test_next_vendor_code_follows_highest_after_a_delete(db: Session):
    from app.models.vendor import Vendor

    db.add_all(
        [
            Vendor(vendor_code="VEN-001", name="Alpha", status="Active"),
            Vendor(vendor_code="VEN-002", name="Beta", status="Active"),
        ]
    )
    db.commit()
    db.delete(db.query(Vendor).filter(Vendor.vendor_code == "VEN-001").one())
    db.commit()
    assert next_vendor_code(db) == "VEN-003"
