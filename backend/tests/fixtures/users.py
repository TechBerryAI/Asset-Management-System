"""Reusable user fixtures."""

from __future__ import annotations

import pytest
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.models.user import User


@pytest.fixture
def admin_user(db: Session) -> User:
    user = User(
        email="admin@test.com",
        full_name="Admin User",
        hashed_password=hash_password("AdminPass123!"),
        role="Admin",
        permissions={},
        is_active=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


@pytest.fixture
def normal_user(db: Session) -> User:
    user = User(
        email="user@test.com",
        full_name="Normal User",
        hashed_password=hash_password("UserPass123!"),
        role="User",
        permissions={},
        is_active=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


@pytest.fixture
def inactive_user(db: Session) -> User:
    user = User(
        email="inactive@test.com",
        full_name="Inactive User",
        hashed_password=hash_password("InactivePass123!"),
        role="Admin",
        permissions={},
        is_active=False,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def _login_headers(client, email: str, password: str) -> dict[str, str]:
    response = client.post("/api/auth/login", data={"username": email, "password": password})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


@pytest.fixture
def user_with_permissions(db: Session):
    def factory(
        email: str = "limited@test.com",
        password: str = "UserPass123!",
        permissions: dict | None = None,
        role: str = "User",
        department: str | None = None,
    ) -> User:
        user = User(
            email=email,
            full_name="Limited User",
            hashed_password=hash_password(password),
            role=role,
            permissions=permissions or {},
            department=department,
            is_active=True,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
        return user

    return factory
