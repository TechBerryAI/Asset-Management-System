"""Departments (Accounts, HR, Operations, IT Admin): the access each one starts with.

Who approves is not decided by department: see test_approval_policy.py (named approvers)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.core.access import DEPARTMENT_ACCESS, DEPARTMENTS
from app.services import notifications
from tests.fixtures.users import _login_headers

PASSWORD = "Reader2026Pass!"


@pytest.fixture(autouse=True)
def no_real_mail(monkeypatch):
    monkeypatch.setattr(notifications, "send_message", lambda config, **kw: None)


def _create(client: TestClient, headers: dict, email: str, department: str | None, **extra):
    return client.post(
        "/api/users",
        headers=headers,
        json={"email": email, "full_name": email.split("@")[0].title(), "password": PASSWORD, "department": department, **extra},
    )


@pytest.mark.integration
@pytest.mark.parametrize("department", DEPARTMENTS)
def test_department_sets_default_access(client: TestClient, auth_headers: dict, department: str):
    created = _create(client, auth_headers, f"{department.lower().replace(' ', '')}@test.com", department)
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["department"] == department
    assert body["permissions"] == DEPARTMENT_ACCESS[department]


@pytest.mark.integration
def test_explicit_permissions_override_the_department_default(client: TestClient, auth_headers: dict):
    created = _create(client, auth_headers, "custom@test.com", "Accounts", permissions={"reports": "read"})
    assert created.json()["permissions"] == {"reports": "read"}


@pytest.mark.integration
def test_unknown_department_is_refused(client: TestClient, auth_headers: dict):
    assert _create(client, auth_headers, "who@test.com", "Marketing").status_code == 400


@pytest.mark.integration
def test_moving_department_applies_that_departments_access(client: TestClient, auth_headers: dict):
    user_id = _create(client, auth_headers, "mover@test.com", "HR").json()["id"]
    moved = client.put(f"/api/users/{user_id}", headers=auth_headers, json={"department": "Operations"})
    assert moved.status_code == 200, moved.text
    assert moved.json()["permissions"] == DEPARTMENT_ACCESS["Operations"]
    # Saving without changing the department keeps whatever access was set.
    again = client.put(f"/api/users/{user_id}", headers=auth_headers, json={"permissions": {"assets": "read"}})
    assert again.json()["permissions"] == {"assets": "read"}
    assert again.json()["department"] == "Operations"
