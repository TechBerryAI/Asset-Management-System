from datetime import date, datetime

from pydantic import BaseModel, EmailStr, Field, field_validator

WORK_DEVICES = ("PERSONAL", "CLIENT", "COMPANY")


def _collapse_text(value: object) -> object:
    if isinstance(value, str):
        return " ".join(value.split())
    return value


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


def _work_device(value: object) -> object:
    """PERSONAL, CLIENT, or COMPANY. Empty stays empty so older records can be filled in later."""
    if value is None:
        return None
    if isinstance(value, str):
        cleaned = value.strip().upper()
        if not cleaned:
            return None
        if cleaned in WORK_DEVICES:
            return cleaned
    raise ValueError("Work device must be Using personal asset, Given by client company, or Company asset")


class EmployeeBase(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    email: EmailStr
    department: str
    designation: str
    location: str
    joining_date: date | None = None
    status: str = "Active"
    work_device: str | None = None

    @field_validator("department", "location", mode="before")
    @classmethod
    def clean_department(cls, value: object) -> object:
        return _collapse_text(value)

    @field_validator("status", mode="before")
    @classmethod
    def clean_status(cls, value: object) -> object:
        return _status(value)

    @field_validator("work_device", mode="before")
    @classmethod
    def clean_work_device(cls, value: object) -> object:
        return _work_device(value)


class EmployeeCreate(EmployeeBase):
    employee_code: str = Field(..., min_length=1, max_length=50)


class EmployeeUpdate(BaseModel):
    employee_code: str | None = Field(None, min_length=1, max_length=50)
    name: str | None = None
    email: EmailStr | None = None
    department: str | None = None
    designation: str | None = None
    location: str | None = None
    joining_date: date | None = None
    status: str | None = None
    work_device: str | None = None

    @field_validator("department", "location", mode="before")
    @classmethod
    def clean_department(cls, value: object) -> object:
        return _collapse_text(value)

    @field_validator("status", mode="before")
    @classmethod
    def clean_status(cls, value: object) -> object:
        return _status(value)

    @field_validator("work_device", mode="before")
    @classmethod
    def clean_work_device(cls, value: object) -> object:
        return _work_device(value)


class EmployeeOut(EmployeeBase):
    id: int
    employee_code: str
    created_at: datetime | None = None

    model_config = {"from_attributes": True}


class EmployeeListOut(EmployeeOut):
    has_assigned_assets: bool = False


class EmployeeAssignedAsset(BaseModel):
    asset_id: int
    asset_code: str
    asset_type_name: str
    brand: str
    model: str
    assigned_date: date
    status: str
    team_department: str | None = None


class EmployeeDetail(EmployeeOut):
    assigned_assets: list[EmployeeAssignedAsset] = []
