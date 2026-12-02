"""Admin-editable settings stored in app_settings. Secrets never go here (they stay in .env)."""

from __future__ import annotations

import copy
from typing import Any

from sqlalchemy.orm import Session

from app.models.files import AppSetting


def get_setting(db: Session, key: str, default: dict[str, Any]) -> dict[str, Any]:
    """The stored value merged over the default, so a new default key always has a value."""
    row = db.get(AppSetting, key)
    merged = copy.deepcopy(default)
    if row is not None and isinstance(row.value, dict):
        _merge(merged, row.value)
    return merged


def _merge(base: dict[str, Any], override: dict[str, Any]) -> None:
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _merge(base[key], value)
        else:
            base[key] = value


def put_setting(db: Session, key: str, value: dict[str, Any], updated_by: str | None) -> AppSetting:
    """Store a setting. The caller commits. The change is captured by the audit trail."""
    row = db.get(AppSetting, key)
    if row is None:
        row = AppSetting(key=key, value=value, updated_by=updated_by)
        db.add(row)
    else:
        row.value = value
        row.updated_by = updated_by
    return row
