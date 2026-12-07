"""Request and response shapes for monthly usage entries on usage-based software plans."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, Field, field_validator


class UsageEntryIn(BaseModel):
    """What was billed for one plan in one month. The month itself is in the URL."""

    amount: Decimal
    currency: str | None = None
    note: str | None = Field(None, max_length=500)

    @field_validator("currency", mode="before")
    @classmethod
    def _currency(cls, value):
        if value is None:
            return None
        text = str(value).strip().upper()
        return text or None

    @field_validator("note", mode="before")
    @classmethod
    def _note(cls, value):
        if value is None:
            return None
        text = str(value).strip()
        return text or None


class UsageEntryOut(BaseModel):
    id: int
    subscription_id: int
    month: str  # YYYY-MM
    amount: Decimal
    currency: str
    note: str | None = None
    recorded_by: str | None = None
    updated_at: datetime | None = None
