from datetime import datetime

from email_validator import EmailNotValidError, validate_email
from pydantic import BaseModel, EmailStr, Field, field_validator


def _status(value: object) -> object:
    """Active or Inactive, whatever the capitals; anything else is refused with a clear message."""
    if value is None:
        return None
    if isinstance(value, str):
        cleaned = value.strip().casefold()
        if cleaned == "active":
            return "Active"
        if cleaned == "inactive":
            return "Inactive"
    raise ValueError("Status must be Active or Inactive")


def _email_list(value: object) -> object:
    """Comma- or semicolon-separated addresses, each checked; stored as "a@x.com, b@y.com"."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("CC list must be text")
    parts = [p.strip() for p in value.replace(";", ",").split(",") if p.strip()]
    clean: list[str] = []
    for part in parts:
        try:
            clean.append(validate_email(part, check_deliverability=False).normalized.lower())
        except EmailNotValidError as exc:
            raise ValueError(f"{part} is not a valid email address") from exc
    if len(clean) > 10:
        raise ValueError("At most 10 CC addresses")
    return ", ".join(dict.fromkeys(clean)) or None


class VendorEmailFields(BaseModel):
    repair_email: EmailStr | None = None
    sales_email: EmailStr | None = None
    cc_emails: str | None = None
    expected_reply_days: int | None = Field(None, ge=1, le=60)

    @field_validator("repair_email", "sales_email", mode="before")
    @classmethod
    def blank_email(cls, value: object) -> object:
        return None if isinstance(value, str) and not value.strip() else value

    @field_validator("cc_emails", mode="before")
    @classmethod
    def clean_cc(cls, value: object) -> object:
        return _email_list(value)


class VendorBase(VendorEmailFields):
    name: str = Field(..., min_length=1, max_length=255)
    contact_person: str | None = None
    email: EmailStr | None = None
    phone: str | None = None
    address: str | None = None
    gst_number: str | None = None
    status: str = "Active"

    @field_validator("status", mode="before")
    @classmethod
    def clean_status(cls, value: object) -> object:
        return _status(value)


class VendorCreate(VendorBase):
    vendor_code: str | None = None


class VendorUpdate(VendorEmailFields):
    vendor_code: str | None = Field(None, min_length=1, max_length=50)
    name: str | None = None
    contact_person: str | None = None
    email: EmailStr | None = None
    phone: str | None = None
    address: str | None = None
    gst_number: str | None = None
    status: str | None = None

    @field_validator("status", mode="before")
    @classmethod
    def clean_status(cls, value: object) -> object:
        return _status(value)


class VendorOut(VendorBase):
    id: int
    vendor_code: str
    created_at: datetime | None = None

    model_config = {"from_attributes": True}


class VendorListOut(VendorOut):
    has_supplied_assets: bool = False


class VendorAssetSummary(BaseModel):
    asset_id: int
    asset_code: str
    asset_type_name: str
    brand: str
    model: str
    purchase_date: str | None = None
    status: str


class VendorHistoryEvent(BaseModel):
    id: int
    asset_id: int
    asset_code: str
    asset_type_name: str
    brand: str
    model: str
    action: str
    description: str
    performed_by: str | None = None
    timestamp: datetime


class VendorDetail(VendorOut):
    assets: list[VendorAssetSummary] = []
    history: list[VendorHistoryEvent] = []
