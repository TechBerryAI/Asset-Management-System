from datetime import datetime

from sqlalchemy import Boolean, DateTime, Integer, String, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class User(Base):
    """Login account. Not linked to an employee, and never created from one."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    full_name: Mapped[str] = mapped_column(String(255), nullable=False)
    hashed_password: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(50), nullable=False, default="Admin")
    # Accounts, HR or Operations. Sets the default access and the approval chain.
    department: Mapped[str | None] = mapped_column(String(30), nullable=True, index=True)
    # A job title such as "CEO". An approval step can be decided by whoever holds it.
    designation: Mapped[str | None] = mapped_column(String(60), nullable=True)
    permissions: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default="{}", default=dict)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # Bumped when the password changes so tokens issued before stop working.
    token_version: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
