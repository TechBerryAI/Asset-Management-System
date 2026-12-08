from datetime import datetime
from typing import Any

from pydantic import BaseModel, EmailStr, Field

from app.core.access import USER_ROLE
from app.schemas.auth import UserOut


class UserCreate(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=1, max_length=255)
    password: str = Field(min_length=1, max_length=128)
    role: str = USER_ROLE
    department: str | None = None
    designation: str | None = Field(default=None, max_length=60)
    # Left out, the department's default access is used.
    permissions: dict[str, str] | None = None


class UserUpdate(BaseModel):
    full_name: str | None = Field(default=None, min_length=1, max_length=255)
    is_active: bool | None = None
    role: str | None = None
    department: str | None = None
    designation: str | None = Field(default=None, max_length=60)
    permissions: dict[str, str] | None = None


class UserListOut(UserOut):
    pass


class AuditEventOut(BaseModel):
    id: int
    created_at: datetime
    action: str
    actor_email: str | None = None
    target: str | None = None
    details: dict[str, Any] | None = None
    client: str | None = None

    model_config = {"from_attributes": True}
