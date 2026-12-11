"""Windows Agent device tracking tables

Revision ID: a1b2c3d4e5f6
Revises: a9d4b7e1c3f5
Create Date: 2026-12-02 15:30:00.000000

Additive only. Creates agent_provisioning_codes, agent_devices,
agent_device_locations, and agent_device_events. Does not alter existing
asset or employee columns.
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "a1b2c3d4e5f6"
down_revision: Union[str, None] = "a9d4b7e1c3f5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _table_exists(bind, name: str) -> bool:
    return (
        bind.execute(
            sa.text(
                """
                SELECT 1
                FROM information_schema.tables
                WHERE table_schema = 'public' AND table_name = :name
                """
            ),
            {"name": name},
        ).first()
        is not None
    )


def upgrade() -> None:
    bind = op.get_bind()

    if not _table_exists(bind, "agent_provisioning_codes"):
        op.create_table(
            "agent_provisioning_codes",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("public_id", sa.String(length=36), nullable=False),
            sa.Column("asset_id", sa.Integer(), sa.ForeignKey("assets.id", ondelete="CASCADE"), nullable=False),
            sa.Column("code_hash", sa.String(length=255), nullable=False),
            sa.Column("code_prefix", sa.String(length=8), nullable=False),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_by_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("created_by_email", sa.String(length=255), nullable=True),
            sa.Column("note", sa.String(length=255), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
            sa.UniqueConstraint("public_id"),
            sa.UniqueConstraint("code_hash"),
        )
        op.create_index("ix_agent_provisioning_codes_public_id", "agent_provisioning_codes", ["public_id"])
        op.create_index("ix_agent_provisioning_codes_asset_id", "agent_provisioning_codes", ["asset_id"])
        op.create_index("ix_agent_provisioning_codes_expires_at", "agent_provisioning_codes", ["expires_at"])
        op.create_index("ix_agent_provisioning_codes_code_prefix", "agent_provisioning_codes", ["code_prefix"])

    if not _table_exists(bind, "agent_devices"):
        op.create_table(
            "agent_devices",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("server_device_id", sa.String(length=36), nullable=False),
            sa.Column("client_device_id", sa.String(length=64), nullable=False),
            sa.Column("asset_id", sa.Integer(), sa.ForeignKey("assets.id", ondelete="SET NULL"), nullable=True),
            sa.Column("hostname", sa.String(length=255), nullable=False),
            sa.Column("manufacturer", sa.String(length=255), nullable=True),
            sa.Column("model", sa.String(length=255), nullable=True),
            sa.Column("reported_serial", sa.String(length=100), nullable=True),
            sa.Column("serial_matches_asset", sa.Boolean(), nullable=True),
            sa.Column("os_edition", sa.String(length=100), nullable=True),
            sa.Column("os_version", sa.String(length=100), nullable=True),
            sa.Column("os_architecture", sa.String(length=50), nullable=True),
            sa.Column("agent_version", sa.String(length=50), nullable=True),
            sa.Column("credential_hash", sa.String(length=255), nullable=False),
            sa.Column("credential_expires_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column(
                "registration_status",
                sa.String(length=32),
                nullable=False,
                server_default="registered",
            ),
            sa.Column("enrolled_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
            sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("last_location_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("last_heartbeat_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("location_status", sa.String(length=32), nullable=True),
            sa.Column("consent_notice_version", sa.Integer(), nullable=True),
            sa.Column("pending_event_count", sa.Integer(), nullable=True),
            sa.Column("last_latitude", sa.Float(), nullable=True),
            sa.Column("last_longitude", sa.Float(), nullable=True),
            sa.Column("last_accuracy_meters", sa.Float(), nullable=True),
            sa.Column("last_location_source", sa.String(length=32), nullable=True),
            sa.Column("last_location_approximate", sa.Boolean(), nullable=True),
            sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("disabled_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("deregistered_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
            sa.UniqueConstraint("server_device_id"),
            sa.UniqueConstraint("client_device_id", name="uq_agent_devices_client_device_id"),
            sa.CheckConstraint(
                "registration_status IN ('registered', 'revoked', 'disabled', 'deregistered')",
                name="ck_agent_devices_registration_status",
            ),
        )
        op.create_index("ix_agent_devices_server_device_id", "agent_devices", ["server_device_id"])
        op.create_index("ix_agent_devices_asset_id", "agent_devices", ["asset_id"])
        op.create_index("ix_agent_devices_last_seen_at", "agent_devices", ["last_seen_at"])
        op.create_index("ix_agent_devices_registration_status", "agent_devices", ["registration_status"])

    if not _table_exists(bind, "agent_device_locations"):
        op.create_table(
            "agent_device_locations",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("device_id", sa.Integer(), sa.ForeignKey("agent_devices.id", ondelete="CASCADE"), nullable=False),
            sa.Column("event_id", postgresql.UUID(as_uuid=False), nullable=False),
            sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("latitude", sa.Float(), nullable=False),
            sa.Column("longitude", sa.Float(), nullable=False),
            sa.Column("accuracy_meters", sa.Float(), nullable=True),
            sa.Column("source", sa.String(length=32), nullable=False, server_default="Unknown"),
            sa.Column("is_approximate", sa.Boolean(), nullable=False, server_default=sa.text("false")),
            sa.Column("received_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
            sa.UniqueConstraint("event_id", name="uq_agent_device_locations_event_id"),
            sa.CheckConstraint(
                "latitude >= -90 AND latitude <= 90",
                name="ck_agent_locations_latitude",
            ),
            sa.CheckConstraint(
                "longitude >= -180 AND longitude <= 180",
                name="ck_agent_locations_longitude",
            ),
        )
        op.create_index("ix_agent_device_locations_device_id", "agent_device_locations", ["device_id"])
        op.create_index(
            "ix_agent_device_locations_device_recorded",
            "agent_device_locations",
            ["device_id", "recorded_at"],
        )

    if not _table_exists(bind, "agent_device_events"):
        op.create_table(
            "agent_device_events",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("device_id", sa.Integer(), sa.ForeignKey("agent_devices.id", ondelete="CASCADE"), nullable=False),
            sa.Column("event_id", postgresql.UUID(as_uuid=False), nullable=False),
            sa.Column("event_type", sa.String(length=32), nullable=False),
            sa.Column("received_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
            sa.Column("payload_note", sa.Text(), nullable=True),
            sa.UniqueConstraint("event_id", name="uq_agent_device_events_event_id"),
        )
        op.create_index("ix_agent_device_events_device_id", "agent_device_events", ["device_id"])


def downgrade() -> None:
    bind = op.get_bind()
    for table in (
        "agent_device_events",
        "agent_device_locations",
        "agent_devices",
        "agent_provisioning_codes",
    ):
        if _table_exists(bind, table):
            op.drop_table(table)
