"""API integration tests for admin user management and module access."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.models.user import User
from tests.fixtures.users import _login_headers


@pytest.mark.integration
def test_admin_can_create_user(client: TestClient, auth_headers: dict, admin_user: User):
    created = client.post(
        "/api/users",
        headers=auth_headers,
        json={
            "email": "viewer@test.com",
            "full_name": "Viewer User",
            "password": "Reader2026Pass!",
            "permissions": {"employees": "read", "assets": "write"},
        },
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["role"] == "User"
    assert body["permissions"]["employees"] == "read"
    assert body["permissions"]["assets"] == "write"

    listed = client.get("/api/users", headers=auth_headers)
    assert listed.status_code == 200
    emails = [row["email"] for row in listed.json()]
    assert admin_user.email in emails
    assert "viewer@test.com" in emails


@pytest.mark.integration
def test_user_cannot_create_account(client: TestClient, user_with_permissions):
    user = user_with_permissions(permissions={"employees": "write"})
    headers = _login_headers(client, user.email, "UserPass123!")
    response = client.post(
        "/api/users",
        headers=headers,
        json={
            "email": "other@test.com",
            "full_name": "Other",
            "password": "OtherPass123!",
            "permissions": {"employees": "read"},
        },
    )
    assert response.status_code == 403
    assert "Admin access required" in response.json()["detail"]


@pytest.mark.integration
def test_readonly_employees_user_cannot_write(client: TestClient, user_with_permissions):
    user = user_with_permissions(permissions={"employees": "read"})
    headers = _login_headers(client, user.email, "UserPass123!")

    listed = client.get("/api/employees", headers=headers)
    assert listed.status_code == 200

    created = client.post(
        "/api/employees",
        headers=headers,
        json={
            "employee_code": "EMP999",
            "name": "Blocked User",
            "email": "blocked@company.com",
            "department": "IT",
            "designation": "Staff",
            "location": "Pune",
            "status": "Active",
        },
    )
    assert created.status_code == 403
    assert "write access" in created.json()["detail"]


@pytest.mark.integration
def test_user_without_assets_permission_cannot_list_assets(
    client: TestClient, user_with_permissions
):
    user = user_with_permissions(permissions={"employees": "read"})
    headers = _login_headers(client, user.email, "UserPass123!")
    response = client.get("/api/assets", headers=headers)
    assert response.status_code == 403
    assert "read access" in response.json()["detail"]


@pytest.mark.integration
def test_admin_has_full_access_with_empty_permissions(
    client: TestClient, auth_headers: dict, admin_user: User
):
    assert admin_user.permissions == {}
    response = client.get("/api/employees", headers=auth_headers)
    assert response.status_code == 200
    me = client.get("/api/auth/me", headers=auth_headers)
    assert me.status_code == 200
    assert me.json()["role"] == "Admin"
    assert me.json()["permissions"] == {}


def _second_admin(user_with_permissions, email: str = "second-admin@test.com") -> User:
    return user_with_permissions(email=email, password="AdminPass123!", role="Admin")


@pytest.mark.integration
def test_admin_cannot_change_own_role_or_status(client: TestClient, auth_headers: dict, admin_user: User):
    for change in ({"is_active": False}, {"role": "User"}):
        response = client.put(f"/api/users/{admin_user.id}", headers=auth_headers, json=change)
        assert response.status_code == 400
        assert "cannot change your own role or status" in response.json()["detail"]

    # Saving the form without changing role or status is fine.
    same = client.put(
        f"/api/users/{admin_user.id}",
        headers=auth_headers,
        json={"role": "Admin", "is_active": True},
    )
    assert same.status_code == 200, same.text


@pytest.mark.integration
def test_admin_cannot_change_own_department(client: TestClient, auth_headers: dict, admin_user: User, db):
    # Moving yourself into IT Admin would hand yourself orders and photo evidence.
    response = client.put(f"/api/users/{admin_user.id}", headers=auth_headers, json={"department": "IT Admin"})
    assert response.status_code == 400
    assert "cannot change your own department" in response.json()["detail"]
    db.refresh(admin_user)
    assert admin_user.department is None

    # Neither can an Admin who already has a department leave it or swap it.
    admin_user.department = "Operations"
    db.commit()
    for department in ("IT Admin", None, ""):
        refused = client.put(f"/api/users/{admin_user.id}", headers=auth_headers, json={"department": department})
        assert refused.status_code == 400, department
    db.refresh(admin_user)
    assert admin_user.department == "Operations"

    # Saving the form with the department they already have is not a change.
    same = client.put(f"/api/users/{admin_user.id}", headers=auth_headers, json={"department": "Operations"})
    assert same.status_code == 200, same.text


@pytest.mark.integration
def test_another_admin_can_change_an_admins_department_and_it_is_audited(
    client: TestClient, auth_headers: dict, admin_user: User, user_with_permissions, db
):
    other = user_with_permissions(email="second.admin@test.com", password="AdminPass123!", role="Admin")
    changed = client.put(f"/api/users/{other.id}", headers=auth_headers, json={"department": "IT Admin"})
    assert changed.status_code == 200, changed.text
    assert changed.json()["department"] == "IT Admin"

    # The new IT Admin still cannot move themselves out again.
    theirs = _login_headers(client, "second.admin@test.com", "AdminPass123!")
    refused = client.put(f"/api/users/{other.id}", headers=theirs, json={"department": "Accounts"})
    assert refused.status_code == 400

    from app.models.audit import AuditEvent

    event = db.query(AuditEvent).filter(AuditEvent.action == "USER_UPDATED", AuditEvent.target == "second.admin@test.com").one()
    assert event.details["department"] == {"from": None, "to": "IT Admin"}


@pytest.mark.integration
def test_admin_cannot_delete_own_account(client: TestClient, auth_headers: dict, admin_user: User):
    response = client.delete(f"/api/users/{admin_user.id}", headers=auth_headers)
    assert response.status_code == 400
    assert "cannot delete your own account" in response.json()["detail"]


@pytest.mark.integration
def test_several_admins_can_exist(client: TestClient, auth_headers: dict, admin_user: User, db):
    created = client.post(
        "/api/users",
        headers=auth_headers,
        json={
            "email": "second-admin@test.com",
            "full_name": "Second Admin",
            "password": "AdminPass123!",
            "role": "Admin",
            "permissions": {"assets": "read"},
        },
    )
    assert created.status_code == 201, created.text
    assert created.json()["role"] == "Admin"
    # An Admin can use every module; module permissions are not stored for Admins.
    assert created.json()["permissions"] == {}

    db.refresh(admin_user)
    assert admin_user.role == "Admin"
    assert db.query(User).filter(User.role == "Admin", User.is_active.is_(True)).count() == 2


@pytest.mark.integration
def test_promoting_a_user_keeps_the_other_admins(
    client: TestClient, auth_headers: dict, admin_user: User, user_with_permissions, db
):
    user = user_with_permissions(permissions={"assets": "read"})
    response = client.put(f"/api/users/{user.id}", headers=auth_headers, json={"role": "Admin"})
    assert response.status_code == 200, response.text
    assert response.json()["role"] == "Admin"
    assert response.json()["permissions"] == {}
    db.refresh(admin_user)
    assert admin_user.role == "Admin"


@pytest.mark.integration
def test_making_someone_admin_does_not_reactivate_them(
    client: TestClient, auth_headers: dict, user_with_permissions, db
):
    user = user_with_permissions()
    user.is_active = False
    db.commit()
    response = client.put(f"/api/users/{user.id}", headers=auth_headers, json={"role": "Admin"})
    assert response.status_code == 200, response.text
    assert response.json()["role"] == "Admin"
    assert response.json()["is_active"] is False


@pytest.mark.integration
def test_demoted_admin_gets_only_the_access_chosen(
    client: TestClient, auth_headers: dict, user_with_permissions, db
):
    other = _second_admin(user_with_permissions)
    response = client.put(
        f"/api/users/{other.id}",
        headers=auth_headers,
        json={"role": "User", "permissions": {"assets": "read", "repairs": "write"}},
    )
    assert response.status_code == 200, response.text
    assert response.json()["role"] == "User"
    assert response.json()["permissions"] == {"assets": "read", "repairs": "write"}

    headers = _login_headers(client, other.email, "AdminPass123!")
    assert client.get("/api/assets", headers=headers).status_code == 200
    assert client.post("/api/employees", headers=headers, json={}).status_code == 403
    assert client.get("/api/users", headers=headers).status_code == 403


@pytest.mark.integration
def test_demoted_admin_without_chosen_access_gets_none(
    client: TestClient, auth_headers: dict, user_with_permissions
):
    other = _second_admin(user_with_permissions)
    response = client.put(f"/api/users/{other.id}", headers=auth_headers, json={"role": "User"})
    assert response.status_code == 200, response.text
    assert response.json()["permissions"] == {}


@pytest.mark.integration
def test_an_admin_can_deactivate_or_delete_another_admin(
    client: TestClient, auth_headers: dict, admin_user: User, user_with_permissions, db
):
    other = _second_admin(user_with_permissions)
    third = _second_admin(user_with_permissions, email="third-admin@test.com")

    deactivated = client.put(f"/api/users/{other.id}", headers=auth_headers, json={"is_active": False})
    assert deactivated.status_code == 200, deactivated.text
    other_headers_attempt = client.post(
        "/api/auth/login", data={"username": other.email, "password": "AdminPass123!"}
    )
    assert other_headers_attempt.status_code == 401
    assert other_headers_attempt.json()["detail"] == "Incorrect email or password"

    deleted = client.delete(f"/api/users/{third.id}", headers=auth_headers)
    assert deleted.status_code == 204, deleted.text
    db.expire_all()
    assert db.query(User).filter(User.id == third.id).first() is None
    assert db.query(User).filter(User.role == "Admin", User.is_active.is_(True)).count() == 1


@pytest.mark.integration
def test_admin_access_ends_on_the_next_request_after_demotion(
    client: TestClient, auth_headers: dict, user_with_permissions
):
    other = _second_admin(user_with_permissions)
    other_headers = _login_headers(client, other.email, "AdminPass123!")
    assert client.get("/api/users", headers=other_headers).status_code == 200

    client.put(f"/api/users/{other.id}", headers=auth_headers, json={"role": "User"})
    assert client.get("/api/users", headers=other_headers).status_code == 403


@pytest.mark.unit
def test_last_active_admin_is_always_kept(db, admin_user: User, inactive_user: User):
    """Reached only by a race (callers are active Admins themselves); checked directly."""
    from fastapi import HTTPException

    from app.routers.users import LAST_ADMIN, _require_another_active_admin

    with pytest.raises(HTTPException) as exc:
        _require_another_active_admin(db, admin_user)
    assert exc.value.detail == LAST_ADMIN


@pytest.mark.integration
def test_write_includes_read(client: TestClient, user_with_permissions):
    user = user_with_permissions(permissions={"employees": "write"})
    headers = _login_headers(client, user.email, "UserPass123!")
    listed = client.get("/api/employees", headers=headers)
    assert listed.status_code == 200
    created = client.post(
        "/api/employees",
        headers=headers,
        json={
            "employee_code": "EMP888",
            "name": "Writer User",
            "email": "writer@company.com",
            "department": "IT",
            "designation": "Staff",
            "location": "Pune",
            "status": "Active",
        },
    )
    assert created.status_code == 201, created.text


@pytest.mark.integration
def test_assignment_writer_can_load_the_lists_its_form_needs(client: TestClient, user_with_permissions):
    user_with_permissions(
        email="clerk@test.com",
        password="ClerkPass123!",
        permissions={"assignments": "write"},
    )
    headers = _login_headers(client, "clerk@test.com", "ClerkPass123!")

    assert client.get("/api/assets?status=AVAILABLE", headers=headers).status_code == 200
    assert client.get("/api/employees?status=Active", headers=headers).status_code == 200
    # Only the lists: other module pages and every write stay closed.
    assert client.get("/api/vendors", headers=headers).status_code == 403
    assert client.get("/api/assets/types", headers=headers).status_code == 403
    assert client.post("/api/employees", headers=headers, json={}).status_code == 403


@pytest.mark.integration
def test_read_only_assignment_user_does_not_get_other_lists(client: TestClient, user_with_permissions):
    user_with_permissions(
        email="viewer@test.com",
        password="Reader2026Pass!",
        permissions={"assignments": "read"},
    )
    headers = _login_headers(client, "viewer@test.com", "Reader2026Pass!")
    assert client.get("/api/assets", headers=headers).status_code == 403
    assert client.get("/api/employees", headers=headers).status_code == 403
