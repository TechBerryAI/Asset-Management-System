"""Startup schema patches can be applied more than once."""

from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.schema_upgrade import apply_pending_schema
from tests.conftest import engine


@pytest.mark.integration
def test_startup_leaves_lifecycle_columns_to_alembic(db: Session):
    from app.schema_upgrade import PATCH_FILES

    assert "add_asset_lifecycle.sql" not in PATCH_FILES

    first = apply_pending_schema(engine)
    second = apply_pending_schema(engine)

    names = {
        row[0]
        for row in db.execute(
            text(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema = 'public' AND ("
                "(table_name = 'asset_types' AND column_name = 'useful_life_years') OR "
                "(table_name = 'assets' AND column_name IN "
                "('first_active_date', 'in_service_date', 'manufacturing_date'))"
                ")"
            )
        )
    }
    assert names == {
        "useful_life_years",
        "first_active_date",
        "in_service_date",
        "manufacturing_date",
    }
    assert first == second
    assert "add_asset_lifecycle.sql" not in second


@pytest.mark.integration
def test_default_useful_life_patch_fills_empty_types_once(db: Session):
    apply_pending_schema(engine)
    db.execute(text("DELETE FROM data_patches WHERE name = 'default_useful_life_v1'"))
    db.execute(
        text(
            "INSERT INTO asset_types (code, name, is_active, useful_life_years) VALUES "
            "('LAPTOP', 'Laptop', TRUE, NULL), "
            "('MONITOR', 'monitor', TRUE, 9.50), "
            "('OTHER', 'Other', TRUE, NULL)"
        )
    )
    db.commit()

    apply_pending_schema(engine)

    def life() -> dict:
        return {
            code: years
            for code, years in db.execute(
                text("SELECT code, useful_life_years FROM asset_types ORDER BY code")
            )
        }

    assert life() == {"LAPTOP": Decimal("5.00"), "MONITOR": Decimal("9.50"), "OTHER": None}

    # An admin clears the value later. Startup must not fill it again.
    db.execute(text("UPDATE asset_types SET useful_life_years = NULL WHERE code = 'LAPTOP'"))
    db.commit()
    apply_pending_schema(engine)

    assert life()["LAPTOP"] is None


HISTORY_ACTIONS_BEFORE = (
    "'PURCHASED', 'RECEIVED', 'ADDED_TO_INVENTORY', 'ASSIGNED', 'RETURNED', 'REASSIGNED', "
    "'SENT_FOR_REPAIR', 'RECEIVED_FROM_REPAIR', 'DUMPED', 'LOST', 'UPDATED'"
)


def _install_old_history_rule(db: Session) -> None:
    """Make the test database look like one created from an older schema.sql."""
    db.execute(text("ALTER TABLE asset_history DROP CONSTRAINT IF EXISTS ck_asset_history_action"))
    db.execute(
        text(
            "ALTER TABLE asset_history ADD CONSTRAINT ck_asset_history_action "
            f"CHECK (action IN ({HISTORY_ACTIONS_BEFORE}))"
        )
    )


def _constraint_def(db: Session, name: str) -> str | None:
    return db.execute(
        text("SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = :name"),
        {"name": name},
    ).scalar()


def _laptop_type(db: Session) -> int:
    return db.execute(
        text(
            "INSERT INTO asset_types (code, name, is_active, track_lifecycle) "
            "VALUES ('LAPTOP', 'Laptop', TRUE, TRUE) RETURNING id"
        )
    ).scalar()


@pytest.mark.integration
def test_health_tracking_patch_upgrades_an_existing_database(db: Session):
    db.execute(text("ALTER TABLE assets DROP CONSTRAINT IF EXISTS ck_assets_lost_fields"))
    _install_old_history_rule(db)
    db.commit()
    apply_pending_schema(engine)
    db.execute(text("DELETE FROM data_patches WHERE name = 'consumables_untracked_v1'"))
    db.execute(
        text(
            "INSERT INTO asset_types (code, name, is_active, track_lifecycle) VALUES "
            "('VGA', 'VGA CABLE', TRUE, TRUE), ('LAPTOP', 'Laptop', TRUE, TRUE)"
        )
    )
    db.commit()

    apply_pending_schema(engine)
    apply_pending_schema(engine)

    tracking = dict(db.execute(text("SELECT code, track_lifecycle FROM asset_types")).all())
    assert tracking == {"VGA": False, "LAPTOP": True}

    # One time only: an admin switching VGA back on is kept.
    db.execute(text("UPDATE asset_types SET track_lifecycle = TRUE WHERE code = 'VGA'"))
    db.commit()
    apply_pending_schema(engine)
    assert db.execute(text("SELECT track_lifecycle FROM asset_types WHERE code = 'VGA'")).scalar() is True

    history_rule = _constraint_def(db, "ck_asset_history_action")
    assert "HEALTH_CHANGED" in history_rule and "FOUND" in history_rule
    assert "SERVER_ROOM_ASSIGNED" in history_rule and "SERVER_ROOM_REMOVED" in history_rule
    assert _constraint_def(db, "ck_assets_lost_fields") is not None


@pytest.mark.integration
def test_new_constraints_accept_valid_rows_and_reject_invalid_ones(db: Session):
    apply_pending_schema(engine)
    _install_old_history_rule(db)
    db.commit()
    apply_pending_schema(engine)

    type_id = _laptop_type(db)
    asset_id = db.execute(
        text(
            "INSERT INTO assets (asset_code, asset_type_id, brand, model, serial_number, status, "
            "condition, lost_at, lost_reason) VALUES ('AST-LAP-00001', :type_id, 'Dell', 'X', "
            "'SN-CK-1', 'LOST', 'Fair', '2026-01-01', 'Stolen') RETURNING id"
        ),
        {"type_id": type_id},
    ).scalar()
    for action in ("FOUND", "HEALTH_CHANGED", "SERVER_ROOM_ASSIGNED", "SERVER_ROOM_REMOVED"):
        db.execute(
            text(
                "INSERT INTO asset_history (asset_id, action, description) "
                "VALUES (:asset_id, :action, 'ok')"
            ),
            {"asset_id": asset_id, "action": action},
        )
    db.commit()

    bad_rows = (
        (
            "INSERT INTO assets (asset_code, asset_type_id, brand, model, serial_number, status, "
            "condition) VALUES ('AST-LAP-00002', :type_id, 'Dell', 'X', 'SN-CK-2', 'LOST', 'Fair')"
        ),
        (
            "INSERT INTO assets (asset_code, asset_type_id, brand, model, serial_number, status, "
            "condition, lost_at, lost_reason) VALUES ('AST-LAP-00003', :type_id, 'Dell', 'X', "
            "'SN-CK-3', 'AVAILABLE', 'Fair', '2026-01-01', 'Stale')"
        ),
    )
    for statement in bad_rows:
        with pytest.raises(IntegrityError):
            db.execute(text(statement), {"type_id": type_id})
            db.commit()
        db.rollback()

    with pytest.raises(IntegrityError):
        db.execute(
            text(
                "INSERT INTO asset_history (asset_id, action, description) "
                "VALUES (:asset_id, 'NOT_AN_ACTION', 'bad')"
            ),
            {"asset_id": asset_id},
        )
        db.commit()
    db.rollback()


@pytest.mark.integration
def test_existing_lost_rows_are_backfilled_before_the_constraint(db: Session):
    db.execute(text("ALTER TABLE assets DROP CONSTRAINT IF EXISTS ck_assets_lost_fields"))
    type_id = _laptop_type(db)
    db.execute(
        text(
            "INSERT INTO assets (asset_code, asset_type_id, brand, model, serial_number, status, "
            "condition) VALUES ('AST-LAP-00009', :type_id, 'Dell', 'X', 'SN-OLD-LOST', 'LOST', 'Fair')"
        ),
        {"type_id": type_id},
    )
    db.commit()

    apply_pending_schema(engine)

    lost_at, lost_reason = db.execute(
        text("SELECT lost_at, lost_reason FROM assets WHERE serial_number = 'SN-OLD-LOST'")
    ).one()
    assert lost_at is not None
    assert lost_reason == "Not recorded"
