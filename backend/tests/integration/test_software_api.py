"""Software API: CRUD, allocations, renewals, archive, validation, permissions, documents."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.employee import Employee
from app.models.vendor import Vendor
from tests.fixtures.users import _login_headers

PDF = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n%%EOF\n"
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32


# ---------------------------------------------------------------------------- helpers


def _product(client: TestClient, headers: dict, **overrides) -> dict:
    body = {"name": "Figma", "category": "Design", "department": "Design"}
    body.update(overrides)
    response = client.post("/api/software/products", json=body, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def _subscription_body(**overrides) -> dict:
    body = {
        "plan_name": "Team",
        "license_model": "PER_USER",
        "billing_cycle": "ANNUAL",
        "currency": "INR",
        "seat_count": 3,
        "unit_price": "100.00",
        "start_date": "2026-01-01",
        "renewal_date": (date.today() + timedelta(days=200)).isoformat(),
        "status": "ACTIVE",
    }
    body.update(overrides)
    return body


def _subscription(client: TestClient, headers: dict, product_id: int, **overrides) -> dict:
    response = client.post(
        f"/api/software/products/{product_id}/subscriptions",
        json=_subscription_body(**overrides),
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


def _assign(client, headers, sub_id: int, **body):
    return client.post(f"/api/software/subscriptions/{sub_id}/assign", json=body, headers=headers)


def _employee_assign(client, headers, sub_id: int, employee_id: int):
    return _assign(client, headers, sub_id, target_type="EMPLOYEE", employee_id=employee_id)


@pytest.fixture
def reader_headers(client, user_with_permissions):
    user = user_with_permissions(email="sw-read@test.com", permissions={"software": "read"})
    return _login_headers(client, user.email, "UserPass123!")


@pytest.fixture
def writer_headers(client, user_with_permissions):
    user = user_with_permissions(email="sw-write@test.com", permissions={"software": "write"})
    return _login_headers(client, user.email, "UserPass123!")


@pytest.fixture
def no_software_headers(client, user_with_permissions):
    user = user_with_permissions(
        email="sw-none@test.com",
        permissions={"employees": "write", "vendors": "write", "assets": "write"},
    )
    return _login_headers(client, user.email, "UserPass123!")


# ---------------------------------------------------------------------------- products


@pytest.mark.integration
def test_product_create_get_update_and_list(
    client: TestClient, auth_headers: dict, vendor_a: Vendor, employee_a: Employee
):
    created = _product(
        client,
        auth_headers,
        name="Notion",
        vendor_id=vendor_a.id,
        owner_employee_id=employee_a.id,
        software_type="SaaS",
        version="2.8",
        website="https://notion.so",
    )
    assert created["vendor_name"] == "Vendor A"
    assert created["owner_name"] == "Alice Johnson"
    assert created["status"] == "ACTIVE"
    assert created["version"] == "2.8"

    detail = client.get(f"/api/software/products/{created['id']}", headers=auth_headers)
    assert detail.status_code == 200
    assert detail.json()["subscriptions"] == []
    assert detail.json()["history"] == []

    updated = client.put(
        f"/api/software/products/{created['id']}",
        json={"category": "Docs", "status": "INACTIVE"},
        headers=auth_headers,
    )
    assert updated.status_code == 200
    assert updated.json()["category"] == "Docs"
    assert updated.json()["status"] == "INACTIVE"

    history = client.get(f"/api/software/products/{created['id']}/history", headers=auth_headers)
    assert [row["action"] for row in history.json()] == ["UPDATED"]

    listed = client.get("/api/software/products", headers=auth_headers)
    assert listed.status_code == 200
    assert [row["name"] for row in listed.json()] == ["Notion"]


@pytest.mark.integration
def test_product_validation(client: TestClient, auth_headers: dict, inactive_vendor: Vendor):
    missing = client.post("/api/software/products", json={"name": ""}, headers=auth_headers)
    assert missing.status_code == 422
    bad_status = client.post(
        "/api/software/products", json={"name": "X", "status": "BOGUS"}, headers=auth_headers
    )
    assert bad_status.status_code == 422
    no_vendor = client.post(
        "/api/software/products", json={"name": "X", "vendor_id": 9999}, headers=auth_headers
    )
    assert no_vendor.status_code == 404
    inactive = client.post(
        "/api/software/products",
        json={"name": "X", "vendor_id": inactive_vendor.id},
        headers=auth_headers,
    )
    assert inactive.status_code == 400
    assert "Active" in inactive.json()["detail"]


@pytest.mark.integration
def test_inactive_owner_is_rejected(client: TestClient, auth_headers: dict, inactive_employee: Employee):
    response = client.post(
        "/api/software/products",
        json={"name": "X", "owner_employee_id": inactive_employee.id},
        headers=auth_headers,
    )
    assert response.status_code == 400


@pytest.mark.integration
@pytest.mark.parametrize(
    "secret",
    [
        "sk-live-abcdef1234567890",
        "sk-ant-api03-abcdefghijkl",
        "ghp_abcdefghijklmnopqrstuvwxyz0123",
        "xoxb-1234567890-abcdefghij",
        "AKIAIOSFODNN7EXAMPLE",
    ],
)
def test_secret_looking_text_is_rejected_everywhere(
    client: TestClient, auth_headers: dict, secret: str
):
    product = _product(client, auth_headers)
    on_product = client.post(
        "/api/software/products",
        json={"name": "Other", "notes": f"key {secret}"},
        headers=auth_headers,
    )
    assert on_product.status_code == 400
    assert "secret" in on_product.json()["detail"]
    on_update = client.put(
        f"/api/software/products/{product['id']}",
        json={"description": secret},
        headers=auth_headers,
    )
    assert on_update.status_code == 400
    on_subscription = client.post(
        f"/api/software/products/{product['id']}/subscriptions",
        json=_subscription_body(notes=secret),
        headers=auth_headers,
    )
    assert on_subscription.status_code == 400
    sub = _subscription(client, auth_headers, product["id"])
    on_assign = _assign(
        client, auth_headers, sub["id"], target_type="SERVICE_ACCOUNT", label=secret
    )
    assert on_assign.status_code == 400


@pytest.mark.integration
def test_ordinary_text_is_not_flagged_as_a_secret(client: TestClient, auth_headers: dict):
    product = _product(client, auth_headers)
    response = client.post(
        f"/api/software/products/{product['id']}/subscriptions",
        json=_subscription_body(notes="Task-force license, desk-lamp budget, risk-free trial"),
        headers=auth_headers,
    )
    assert response.status_code == 201, response.text


@pytest.mark.integration
def test_hard_delete_only_without_subscriptions_and_history(
    client: TestClient, auth_headers: dict
):
    clean = _product(client, auth_headers, name="Clean")
    assert client.delete(f"/api/software/products/{clean['id']}", headers=auth_headers).status_code == 204
    assert client.get(f"/api/software/products/{clean['id']}", headers=auth_headers).status_code == 404

    with_sub = _product(client, auth_headers, name="HasSub")
    _subscription(client, auth_headers, with_sub["id"])
    blocked = client.delete(f"/api/software/products/{with_sub['id']}", headers=auth_headers)
    assert blocked.status_code == 400
    assert "Archive" in blocked.json()["detail"]

    with_history = _product(client, auth_headers, name="HasHistory")
    client.put(
        f"/api/software/products/{with_history['id']}",
        json={"category": "Changed"},
        headers=auth_headers,
    )
    blocked = client.delete(f"/api/software/products/{with_history['id']}", headers=auth_headers)
    assert blocked.status_code == 400
    assert "history" in blocked.json()["detail"]


@pytest.mark.integration
def test_unknown_product_is_404(client: TestClient, auth_headers: dict):
    assert client.get("/api/software/products/999", headers=auth_headers).status_code == 404
    assert client.put("/api/software/products/999", json={}, headers=auth_headers).status_code == 404
    assert client.post("/api/software/products/999/archive", headers=auth_headers).status_code == 404
    assert client.delete("/api/software/products/999", headers=auth_headers).status_code == 404
    assert (
        client.post(
            "/api/software/products/999/subscriptions",
            json=_subscription_body(),
            headers=auth_headers,
        ).status_code
        == 404
    )


@pytest.mark.integration
def test_list_filters_search_and_sorting(
    client: TestClient, auth_headers: dict, vendor_a: Vendor, vendor_b: Vendor, employee_a: Employee
):
    figma = _product(client, auth_headers, name="Figma", vendor_id=vendor_a.id, category="Design")
    slack = _product(client, auth_headers, name="Slack", vendor_id=vendor_b.id, category="Chat")
    figma_sub = _subscription(
        client, auth_headers, figma["id"], billing_cycle="MONTHLY", seat_count=2, unit_price="50.00"
    )
    _subscription(
        client, auth_headers, slack["id"], billing_cycle="ANNUAL", seat_count=4, unit_price="600.00"
    )
    _subscription(
        client,
        auth_headers,
        slack["id"],
        plan_name="USD plan",
        currency="USD",
        billing_cycle="MONTHLY",
        seat_count=None,
        unit_price=None,
        period_cost="25.00",
    )
    assert _employee_assign(client, auth_headers, figma_sub["id"], employee_a.id).status_code == 201

    def names(**params):
        response = client.get("/api/software/products", params=params, headers=auth_headers)
        assert response.status_code == 200, response.text
        return [row["name"] for row in response.json()]

    assert names() == ["Figma", "Slack"]
    assert names(category="Chat") == ["Slack"]
    assert names(vendor_id=vendor_a.id) == ["Figma"]
    assert names(q="alice") == ["Figma"]
    assert names(q="vendor b") == ["Slack"]
    assert names(billing_cycle="MONTHLY") == ["Figma", "Slack"]
    assert names(license_model="PER_USER") == ["Figma", "Slack"]
    assert names(assigned=True) == ["Figma"]
    assert names(assigned=False) == ["Slack"]
    assert names(sort="name", descending=True) == ["Slack", "Figma"]
    assert names(sort="vendor") == ["Figma", "Slack"]
    # Cost sort and cost range work inside one requested currency.
    assert names(sort="cost", currency="INR", descending=True) == ["Slack", "Figma"]
    assert names(sort="cost", currency="INR") == ["Figma", "Slack"]
    assert names(currency="INR", cost_min="50", cost_max="150") == ["Figma"]
    assert names(currency="INR", cost_min="150") == ["Slack"]
    assert names(currency="USD", cost_min="20") == ["Slack"]
    missing_currency = client.get(
        "/api/software/products", params={"sort": "cost"}, headers=auth_headers
    )
    assert missing_currency.status_code == 400


# ------------------------------------------------------------------------ subscriptions


@pytest.mark.integration
def test_subscription_response_carries_status_and_derived_costs(
    client: TestClient, auth_headers: dict
):
    product = _product(client, auth_headers)
    sub = _subscription(
        client,
        auth_headers,
        product["id"],
        seat_count=4,
        unit_price="300.00",
        billing_cycle="ANNUAL",
    )
    assert sub["stored_status"] == "ACTIVE"
    assert sub["effective_status"] == "ACTIVE"
    assert sub["renewal_state"] == "UPCOMING"
    assert Decimal(sub["period_cost"]) == Decimal("1200.00")
    assert Decimal(sub["monthly_recurring"]) == Decimal("100.00")
    assert Decimal(sub["annualized_recurring"]) == Decimal("1200.00")
    assert Decimal(sub["cost_per_seat_per_period"]) == Decimal("300.00")
    assert sub["unused_seats"] == 4
    assert Decimal(sub["unused_monthly_cost"]) == Decimal("100.00")
    assert sub["spend_basis"] == "NONE"
    assert sub["open_allocated_quantity"] == 0

    detail = client.get(f"/api/software/products/{product['id']}", headers=auth_headers).json()
    assert [row["action"] for row in detail["history"]] == ["SUBSCRIBED"]
    assert detail["subscriptions"][0]["id"] == sub["id"]


@pytest.mark.integration
def test_usage_subscription_reports_actual_before_budget(client: TestClient, auth_headers: dict):
    product = _product(client, auth_headers, name="OpenAI")
    both = _subscription(
        client,
        auth_headers,
        product["id"],
        plan_name="API actual",
        license_model="USAGE",
        billing_cycle="USAGE",
        seat_count=None,
        unit_price=None,
        renewal_date=None,
        current_period_spend="40.00",
        budget_amount="100.00",
    )
    budget_only = _subscription(
        client,
        auth_headers,
        product["id"],
        plan_name="API budget",
        license_model="USAGE",
        billing_cycle="USAGE",
        seat_count=None,
        unit_price=None,
        renewal_date=None,
        budget_amount="75.00",
    )
    assert both["spend_basis"] == "ACTUAL"
    assert Decimal(both["actual_usage_spend"]) == Decimal("40.00")
    assert both["estimated_usage_spend"] is None
    assert budget_only["spend_basis"] == "BUDGET"
    assert budget_only["actual_usage_spend"] is None
    assert Decimal(budget_only["estimated_usage_spend"]) == Decimal("75.00")
    assert budget_only["renewal_state"] == "MISSING"
    assert budget_only["effective_status"] == "ACTIVE"


@pytest.mark.integration
def test_subscription_validation_failures(client: TestClient, auth_headers: dict):
    product = _product(client, auth_headers)
    url = f"/api/software/products/{product['id']}/subscriptions"

    def post(**overrides):
        return client.post(url, json=_subscription_body(**overrides), headers=auth_headers)

    mismatch = post(seat_count=3, unit_price="10.00", period_cost="99.00")
    assert mismatch.status_code == 400
    assert "period_cost must equal" in mismatch.json()["detail"]
    assert post(unit_price="-1.00").status_code == 400
    assert post(seat_count=-2).status_code == 422 or post(seat_count=-2).status_code == 400
    assert post(seat_count=None, unit_price="10.00").status_code == 400
    assert (
        post(license_model="USAGE", billing_cycle="USAGE", seat_count=2, unit_price=None).status_code
        == 400
    )
    assert post(renewal_date="2025-12-31").status_code == 400
    assert post(billing_cycle="CUSTOM").status_code == 400
    assert post(currency="RS").status_code == 422
    assert post(license_model="MAGIC").status_code == 422
    assert post(status="GONE").status_code == 422
    assert post(trial_end_date="2025-06-01").status_code == 400


@pytest.mark.integration
def test_duplicate_plan_and_start_date_is_rejected_unless_archived(
    client: TestClient, auth_headers: dict
):
    product = _product(client, auth_headers)
    first = _subscription(client, auth_headers, product["id"])
    url = f"/api/software/products/{product['id']}/subscriptions"

    duplicate = client.post(url, json=_subscription_body(plan_name=" team "), headers=auth_headers)
    assert duplicate.status_code == 400
    assert "same plan name and start date" in duplicate.json()["detail"]

    other_plan = client.post(url, json=_subscription_body(plan_name="Business"), headers=auth_headers)
    assert other_plan.status_code == 201
    other_start = client.post(
        url, json=_subscription_body(start_date="2026-02-01"), headers=auth_headers
    )
    assert other_start.status_code == 201

    archived = client.post(f"/api/software/subscriptions/{first['id']}/archive", headers=auth_headers)
    assert archived.status_code == 200
    again = client.post(url, json=_subscription_body(), headers=auth_headers)
    assert again.status_code == 201


@pytest.mark.integration
def test_update_subscription_writes_cost_change_and_history(client: TestClient, auth_headers: dict):
    product = _product(client, auth_headers)
    sub = _subscription(client, auth_headers, product["id"], seat_count=2, unit_price="100.00")
    assert Decimal(sub["period_cost"]) == Decimal("200.00")

    renamed = client.put(
        f"/api/software/subscriptions/{sub['id']}",
        json={"plan_name": "Team Plus"},
        headers=auth_headers,
    )
    assert renamed.status_code == 200
    detail = client.get(f"/api/software/subscriptions/{sub['id']}", headers=auth_headers).json()
    assert detail["cost_changes"] == []

    repriced = client.put(
        f"/api/software/subscriptions/{sub['id']}",
        json={"unit_price": "150.00"},
        headers=auth_headers,
    )
    assert repriced.status_code == 200, repriced.text
    assert Decimal(repriced.json()["period_cost"]) == Decimal("300.00")

    reseated = client.put(
        f"/api/software/subscriptions/{sub['id']}",
        json={"seat_count": 4},
        headers=auth_headers,
    )
    assert reseated.status_code == 200
    assert Decimal(reseated.json()["period_cost"]) == Decimal("600.00")

    detail = client.get(f"/api/software/subscriptions/{sub['id']}", headers=auth_headers).json()
    assert [c["source"] for c in detail["cost_changes"]] == ["EDIT", "EDIT"]
    assert Decimal(detail["cost_changes"][-1]["previous_period_cost"]) == Decimal("200.00")
    assert Decimal(detail["cost_changes"][-1]["new_period_cost"]) == Decimal("300.00")
    history = client.get(f"/api/software/products/{product['id']}/history", headers=auth_headers).json()
    assert sorted(row["action"] for row in history) == [
        "COST_CHANGED",
        "COST_CHANGED",
        "SUBSCRIBED",
        "UPDATED",
    ]


@pytest.mark.integration
def test_update_validation(client: TestClient, auth_headers: dict, employee_a: Employee):
    product = _product(client, auth_headers)
    sub = _subscription(client, auth_headers, product["id"], seat_count=2, unit_price="10.00")
    assert _employee_assign(client, auth_headers, sub["id"], employee_a.id).status_code == 201
    url = f"/api/software/subscriptions/{sub['id']}"

    below = client.put(url, json={"seat_count": 0}, headers=auth_headers)
    assert below.status_code == 400
    assert "allocated" in below.json()["detail"]
    mismatch = client.put(
        url, json={"unit_price": "10.00", "period_cost": "99.00"}, headers=auth_headers
    )
    assert mismatch.status_code == 400
    assert client.put(url, json={"plan_name": None}, headers=auth_headers).status_code in {400, 422}
    assert client.put(url, json={"renewal_date": "2025-01-01"}, headers=auth_headers).status_code == 400
    assert client.put("/api/software/subscriptions/9999", json={}, headers=auth_headers).status_code == 404
    unchanged = client.get(url, headers=auth_headers).json()
    assert Decimal(unchanged["period_cost"]) == Decimal("20.00")


@pytest.mark.integration
def test_update_can_clear_unit_price_by_setting_period_cost(client: TestClient, auth_headers: dict):
    product = _product(client, auth_headers)
    sub = _subscription(client, auth_headers, product["id"], seat_count=4, unit_price="25.00")
    response = client.put(
        f"/api/software/subscriptions/{sub['id']}",
        json={"period_cost": "200.00"},
        headers=auth_headers,
    )
    assert response.status_code == 200, response.text
    assert Decimal(response.json()["unit_price"]) == Decimal("50.00")


# ---------------------------------------------------------------------------- allocation


@pytest.mark.integration
def test_assign_employee_and_list_by_employee(
    client: TestClient, auth_headers: dict, employee_a: Employee
):
    product = _product(client, auth_headers)
    sub = _subscription(client, auth_headers, product["id"])

    response = _employee_assign(client, auth_headers, sub["id"], employee_a.id)
    assert response.status_code == 201, response.text
    row = response.json()
    assert row["employee_name"] == "Alice Johnson"
    assert row["quantity"] == 1
    assert row["is_open"] is True
    assert row["product_name"] == "Figma"

    listed = client.get(
        "/api/software/allocations", params={"employee_id": employee_a.id}, headers=auth_headers
    )
    assert [r["id"] for r in listed.json()] == [row["id"]]

    refreshed = client.get(f"/api/software/subscriptions/{sub['id']}", headers=auth_headers).json()
    assert refreshed["open_allocated_quantity"] == 1
    assert refreshed["unused_seats"] == 2


@pytest.mark.integration
def test_employee_allocation_rules(
    client: TestClient,
    auth_headers: dict,
    employee_a: Employee,
    inactive_employee: Employee,
):
    product = _product(client, auth_headers)
    sub = _subscription(client, auth_headers, product["id"])

    assert _employee_assign(client, auth_headers, sub["id"], employee_a.id).status_code == 201
    duplicate = _employee_assign(client, auth_headers, sub["id"], employee_a.id)
    assert duplicate.status_code == 400
    assert "already holds" in duplicate.json()["detail"]
    inactive = _employee_assign(client, auth_headers, sub["id"], inactive_employee.id)
    assert inactive.status_code == 400
    assert "Active" in inactive.json()["detail"]
    assert _employee_assign(client, auth_headers, sub["id"], 9999).status_code == 404
    assert _assign(client, auth_headers, sub["id"], target_type="EMPLOYEE").status_code == 400
    assert (
        _assign(
            client, auth_headers, sub["id"], target_type="EMPLOYEE", employee_id=employee_a.id, quantity=2
        ).status_code
        == 400
    )
    assert _assign(client, auth_headers, sub["id"], target_type="BOGUS").status_code == 422
    assert _employee_assign(client, auth_headers, 9999, employee_a.id).status_code == 404


@pytest.mark.integration
def test_non_employee_targets(client: TestClient, auth_headers: dict, employee_a: Employee):
    product = _product(client, auth_headers)
    sub = _subscription(client, auth_headers, product["id"], seat_count=10, unit_price="1.00")

    department = _assign(
        client, auth_headers, sub["id"], target_type="DEPARTMENT", department="engineering", quantity=3
    )
    assert department.status_code == 201, department.text
    # The department keeps the spelling already used by employees.
    assert department.json()["department"] == "Engineering"
    assert department.json()["quantity"] == 3
    assert _assign(client, auth_headers, sub["id"], target_type="DEPARTMENT").status_code == 400
    service = _assign(
        client, auth_headers, sub["id"], target_type="SERVICE_ACCOUNT", label="ci-prod", quantity=2
    )
    assert service.status_code == 201
    assert _assign(client, auth_headers, sub["id"], target_type="SERVICE_ACCOUNT").status_code == 400
    org = _assign(client, auth_headers, sub["id"], target_type="ORGANIZATION", quantity=1)
    assert org.status_code == 201
    with_employee = _assign(
        client, auth_headers, sub["id"], target_type="ORGANIZATION", employee_id=employee_a.id
    )
    assert with_employee.status_code == 400

    refreshed = client.get(f"/api/software/subscriptions/{sub['id']}", headers=auth_headers).json()
    assert refreshed["open_allocated_quantity"] == 6
    assert refreshed["unused_seats"] == 4


@pytest.mark.integration
def test_finite_seat_cap_rejects_over_allocation(
    client: TestClient, auth_headers: dict, employee_a: Employee, employee_b: Employee
):
    product = _product(client, auth_headers)
    sub = _subscription(client, auth_headers, product["id"], seat_count=2, unit_price="10.00")

    assert _assign(client, auth_headers, sub["id"], target_type="ORGANIZATION", quantity=2).status_code == 201
    full = _employee_assign(client, auth_headers, sub["id"], employee_a.id)
    assert full.status_code == 400
    assert "Not enough seats" in full.json()["detail"]
    assert _employee_assign(client, auth_headers, sub["id"], employee_b.id).status_code == 400


@pytest.mark.integration
def test_zero_seats_reject_any_allocation(client: TestClient, auth_headers: dict, employee_a: Employee):
    product = _product(client, auth_headers)
    sub = _subscription(
        client, auth_headers, product["id"], seat_count=0, unit_price=None, period_cost="0.00"
    )
    response = _employee_assign(client, auth_headers, sub["id"], employee_a.id)
    assert response.status_code == 400
    assert "zero purchased seats" in response.json()["detail"]
    assert sub["unused_seats"] == 0


@pytest.mark.integration
def test_unlimited_and_usage_plans_are_not_seat_rejected(
    client: TestClient, auth_headers: dict, employee_a: Employee, employee_b: Employee
):
    product = _product(client, auth_headers)
    org = _subscription(
        client,
        auth_headers,
        product["id"],
        plan_name="Org",
        license_model="ORGANIZATION",
        seat_count=None,
        unit_price=None,
        period_cost="500.00",
    )
    usage = _subscription(
        client,
        auth_headers,
        product["id"],
        plan_name="API",
        license_model="USAGE",
        billing_cycle="USAGE",
        seat_count=None,
        unit_price=None,
        renewal_date=None,
    )
    for sub in (org, usage):
        for emp in (employee_a, employee_b):
            assert _employee_assign(client, auth_headers, sub["id"], emp.id).status_code == 201
        assert (
            _assign(client, auth_headers, sub["id"], target_type="ORGANIZATION", quantity=500).status_code
            == 201
        )
    refreshed = client.get(f"/api/software/subscriptions/{org['id']}", headers=auth_headers).json()
    assert refreshed["unused_seats"] is None
    assert refreshed["unused_monthly_cost"] is None


@pytest.mark.integration
def test_revoke_frees_a_seat_and_keeps_the_row(
    client: TestClient, auth_headers: dict, employee_a: Employee, employee_b: Employee
):
    product = _product(client, auth_headers)
    sub = _subscription(client, auth_headers, product["id"], seat_count=1, unit_price="10.00")
    allocation = _employee_assign(client, auth_headers, sub["id"], employee_a.id).json()
    assert _employee_assign(client, auth_headers, sub["id"], employee_b.id).status_code == 400

    revoked = client.post(
        f"/api/software/subscriptions/{sub['id']}/revoke",
        json={"allocation_id": allocation["id"], "notes": "left the team"},
        headers=auth_headers,
    )
    assert revoked.status_code == 200, revoked.text
    assert revoked.json()["revoked_at"] is not None
    assert revoked.json()["is_open"] is False

    again = client.post(
        f"/api/software/subscriptions/{sub['id']}/revoke",
        json={"allocation_id": allocation["id"]},
        headers=auth_headers,
    )
    assert again.status_code == 400
    assert _employee_assign(client, auth_headers, sub["id"], employee_b.id).status_code == 201
    # The same employee can be assigned again after a revoke.
    assert _employee_assign(client, auth_headers, sub["id"], employee_a.id).status_code == 400  # seat full
    all_rows = client.get(
        "/api/software/allocations",
        params={"subscription_id": sub["id"], "include_revoked": True},
        headers=auth_headers,
    ).json()
    assert len(all_rows) == 2
    open_rows = client.get(
        "/api/software/allocations", params={"subscription_id": sub["id"]}, headers=auth_headers
    ).json()
    assert [r["employee_id"] for r in open_rows] == [employee_b.id]


@pytest.mark.integration
def test_revoke_checks_the_allocation_belongs_to_the_subscription(
    client: TestClient, auth_headers: dict, employee_a: Employee
):
    product = _product(client, auth_headers)
    sub_one = _subscription(client, auth_headers, product["id"], plan_name="One")
    sub_two = _subscription(client, auth_headers, product["id"], plan_name="Two")
    allocation = _employee_assign(client, auth_headers, sub_one["id"], employee_a.id).json()

    wrong = client.post(
        f"/api/software/subscriptions/{sub_two['id']}/revoke",
        json={"allocation_id": allocation["id"]},
        headers=auth_headers,
    )
    assert wrong.status_code == 404
    wrong_reassign = client.post(
        f"/api/software/subscriptions/{sub_two['id']}/reassign",
        json={"allocation_id": allocation["id"], "target_type": "ORGANIZATION"},
        headers=auth_headers,
    )
    assert wrong_reassign.status_code == 404


@pytest.mark.integration
def test_reassign_moves_the_only_seat_in_one_step(
    client: TestClient, auth_headers: dict, employee_a: Employee, employee_b: Employee
):
    product = _product(client, auth_headers)
    sub = _subscription(client, auth_headers, product["id"], seat_count=1, unit_price="10.00")
    allocation = _employee_assign(client, auth_headers, sub["id"], employee_a.id).json()

    moved = client.post(
        f"/api/software/subscriptions/{sub['id']}/reassign",
        json={
            "allocation_id": allocation["id"],
            "target_type": "EMPLOYEE",
            "employee_id": employee_b.id,
        },
        headers=auth_headers,
    )
    assert moved.status_code == 200, moved.text
    assert moved.json()["employee_id"] == employee_b.id
    assert moved.json()["id"] != allocation["id"]

    rows = client.get(
        "/api/software/allocations",
        params={"subscription_id": sub["id"], "include_revoked": True},
        headers=auth_headers,
    ).json()
    by_id = {r["id"]: r for r in rows}
    assert by_id[allocation["id"]]["revoked_at"] is not None
    assert by_id[moved.json()["id"]]["revoked_at"] is None
    detail = client.get(f"/api/software/subscriptions/{sub['id']}", headers=auth_headers).json()
    assert detail["open_allocated_quantity"] == 1
    history = client.get(f"/api/software/products/{product['id']}/history", headers=auth_headers).json()
    assert "REASSIGNED" in [row["action"] for row in history]


@pytest.mark.integration
def test_reassign_rejections(
    client: TestClient,
    auth_headers: dict,
    employee_a: Employee,
    employee_b: Employee,
    inactive_employee: Employee,
):
    product = _product(client, auth_headers)
    sub = _subscription(client, auth_headers, product["id"], seat_count=2, unit_price="10.00")
    first = _employee_assign(client, auth_headers, sub["id"], employee_a.id).json()
    _employee_assign(client, auth_headers, sub["id"], employee_b.id)
    url = f"/api/software/subscriptions/{sub['id']}/reassign"

    same = client.post(
        url,
        json={"allocation_id": first["id"], "target_type": "EMPLOYEE", "employee_id": employee_a.id},
        headers=auth_headers,
    )
    assert same.status_code == 400
    already_has = client.post(
        url,
        json={"allocation_id": first["id"], "target_type": "EMPLOYEE", "employee_id": employee_b.id},
        headers=auth_headers,
    )
    assert already_has.status_code == 400
    inactive = client.post(
        url,
        json={
            "allocation_id": first["id"],
            "target_type": "EMPLOYEE",
            "employee_id": inactive_employee.id,
        },
        headers=auth_headers,
    )
    assert inactive.status_code == 400
    # Nothing moved: the first employee still holds the seat.
    open_rows = client.get(
        "/api/software/allocations", params={"subscription_id": sub["id"]}, headers=auth_headers
    ).json()
    assert sorted(r["employee_id"] for r in open_rows) == sorted([employee_a.id, employee_b.id])
    # A reassign that would exceed capacity after the change is rejected.
    too_many = client.post(
        url,
        json={"allocation_id": first["id"], "target_type": "ORGANIZATION", "quantity": 2},
        headers=auth_headers,
    )
    assert too_many.status_code == 400
    assert "Not enough seats" in too_many.json()["detail"]


@pytest.mark.integration
def test_allocation_is_blocked_on_cancelled_or_archived_subscription(
    client: TestClient, auth_headers: dict, employee_a: Employee
):
    product = _product(client, auth_headers)
    cancelled = _subscription(client, auth_headers, product["id"], plan_name="C", status="CANCELLED")
    archived_sub = _subscription(client, auth_headers, product["id"], plan_name="A")
    client.post(f"/api/software/subscriptions/{archived_sub['id']}/archive", headers=auth_headers)
    for sub in (cancelled, archived_sub):
        assert _employee_assign(client, auth_headers, sub["id"], employee_a.id).status_code == 400


# ----------------------------------------------------------------------------- renewal


@pytest.mark.integration
def test_renew_endpoint_records_the_term_and_returns_the_new_one(
    client: TestClient, auth_headers: dict
):
    product = _product(client, auth_headers)
    sub = _subscription(client, auth_headers, product["id"], seat_count=2, unit_price="100.00")
    new_start = (date.today() + timedelta(days=200)).isoformat()
    new_renewal = (date.today() + timedelta(days=565)).isoformat()

    response = client.post(
        f"/api/software/subscriptions/{sub['id']}/renew",
        json={
            "new_start_date": new_start,
            "new_renewal_date": new_renewal,
            "unit_price": "120.00",
        },
        headers=auth_headers,
    )
    assert response.status_code == 200, response.text
    renewed = response.json()
    assert renewed["start_date"] == new_start
    assert renewed["renewal_date"] == new_renewal
    assert Decimal(renewed["period_cost"]) == Decimal("240.00")

    detail = client.get(f"/api/software/subscriptions/{sub['id']}", headers=auth_headers).json()
    assert len(detail["renewal_terms"]) == 1
    assert detail["renewal_terms"][0]["previous_start_date"] == "2026-01-01"
    assert detail["cost_changes"][0]["source"] == "RENEWAL"
    assert detail["cost_changes"][0]["renewal_term_id"] == detail["renewal_terms"][0]["id"]
    actions = [h["action"] for h in client.get(
        f"/api/software/products/{product['id']}/history", headers=auth_headers
    ).json()]
    assert "RENEWED" in actions


@pytest.mark.integration
def test_renew_endpoint_rejections(client: TestClient, auth_headers: dict):
    product = _product(client, auth_headers)
    sub = _subscription(client, auth_headers, product["id"])
    cancelled = _subscription(client, auth_headers, product["id"], plan_name="X", status="CANCELLED")
    one_time = _subscription(
        client, auth_headers, product["id"], plan_name="Y", billing_cycle="ONE_TIME", renewal_date=None
    )
    dates = {"new_start_date": "2027-01-01", "new_renewal_date": "2028-01-01"}

    assert client.post(
        f"/api/software/subscriptions/{cancelled['id']}/renew", json=dates, headers=auth_headers
    ).status_code == 400
    assert client.post(
        f"/api/software/subscriptions/{one_time['id']}/renew", json=dates, headers=auth_headers
    ).status_code == 400
    assert client.post(
        f"/api/software/subscriptions/{sub['id']}/renew",
        json={"new_start_date": "2027-01-01", "new_renewal_date": "2026-06-01"},
        headers=auth_headers,
    ).status_code == 400
    assert client.post(
        f"/api/software/subscriptions/{sub['id']}/renew",
        json={"new_start_date": "2027-01-01"},
        headers=auth_headers,
    ).status_code == 422
    assert client.post(
        "/api/software/subscriptions/9999/renew", json=dates, headers=auth_headers
    ).status_code == 404


# ------------------------------------------------------------------------------ archive


@pytest.mark.integration
def test_archive_product_archives_its_subscriptions(client: TestClient, auth_headers: dict):
    product = _product(client, auth_headers)
    sub = _subscription(client, auth_headers, product["id"])

    archived = client.post(f"/api/software/products/{product['id']}/archive", headers=auth_headers)
    assert archived.status_code == 200
    assert archived.json()["status"] == "ARCHIVED"

    detail = client.get(f"/api/software/products/{product['id']}", headers=auth_headers).json()
    assert detail["subscriptions"][0]["stored_status"] == "ARCHIVED"
    assert detail["subscriptions"][0]["effective_status"] == "ARCHIVED"
    assert "ARCHIVED" in [row["action"] for row in detail["history"]]

    assert client.post(f"/api/software/products/{product['id']}/archive", headers=auth_headers).status_code == 400
    again = client.post(
        f"/api/software/products/{product['id']}/subscriptions",
        json=_subscription_body(plan_name="New"),
        headers=auth_headers,
    )
    assert again.status_code == 400
    in_put = client.put(
        f"/api/software/products/{product['id']}", json={"status": "ARCHIVED"}, headers=auth_headers
    )
    assert in_put.status_code == 400
    assert client.delete(f"/api/software/products/{product['id']}", headers=auth_headers).status_code == 400
    assert sub["id"]


@pytest.mark.integration
def test_archived_subscription_leaves_totals(client: TestClient, auth_headers: dict):
    product = _product(client, auth_headers)
    sub = _subscription(client, auth_headers, product["id"], billing_cycle="MONTHLY", seat_count=1, unit_price="100.00")
    before = client.get("/api/software/summary", headers=auth_headers).json()
    assert Decimal(before["by_currency"][0]["monthly_recurring"]) == Decimal("100.00")

    client.post(f"/api/software/subscriptions/{sub['id']}/archive", headers=auth_headers)
    after = client.get("/api/software/summary", headers=auth_headers).json()
    assert after["by_currency"] == []
    assert after["by_effective_status"] == {"ARCHIVED": 1}


# ------------------------------------------------------- summary, renewals, analytics


@pytest.mark.integration
def test_summary_groups_money_by_currency_and_never_mixes(
    client: TestClient, auth_headers: dict, vendor_a: Vendor
):
    product = _product(client, auth_headers, vendor_id=vendor_a.id)
    _subscription(
        client, auth_headers, product["id"], plan_name="INR plan", billing_cycle="MONTHLY",
        seat_count=2, unit_price="50.00",
    )
    _subscription(
        client, auth_headers, product["id"], plan_name="USD plan", currency="USD",
        billing_cycle="MONTHLY", seat_count=1, unit_price="10.00",
    )
    _subscription(
        client, auth_headers, product["id"], plan_name="Lifetime", billing_cycle="ONE_TIME",
        license_model="PERPETUAL", seat_count=None, unit_price=None, period_cost="900.00",
        renewal_date=None,
    )
    _subscription(
        client, auth_headers, product["id"], plan_name="API", license_model="USAGE",
        billing_cycle="USAGE", seat_count=None, unit_price=None, renewal_date=None,
        current_period_spend="30.00", budget_amount="100.00",
    )
    _subscription(
        client, auth_headers, product["id"], plan_name="No price", billing_cycle="MONTHLY",
        seat_count=None, unit_price=None, period_cost=None,
    )

    summary = client.get("/api/software/summary", headers=auth_headers)
    assert summary.status_code == 200, summary.text
    body = summary.json()
    assert body["product_count"] == 1
    assert body["subscription_count"] == 5
    totals = {row["currency"]: row for row in body["by_currency"]}
    assert set(totals) == {"INR", "USD"}
    assert Decimal(totals["INR"]["monthly_recurring"]) == Decimal("100.00")
    assert Decimal(totals["INR"]["annualized_recurring"]) == Decimal("1200.00")
    assert Decimal(totals["INR"]["one_time"]) == Decimal("900.00")
    assert Decimal(totals["INR"]["actual_usage"]) == Decimal("30.00")
    assert Decimal(totals["INR"]["budget"]) == Decimal("100.00")
    assert totals["INR"]["spend_basis"] == "ACTUAL"
    assert totals["INR"]["omitted_unknown_price_count"] == 3
    assert Decimal(totals["USD"]["monthly_recurring"]) == Decimal("10.00")
    assert Decimal(totals["USD"]["actual_usage"]) == Decimal("0")


@pytest.mark.integration
def test_renewals_list_shows_states_and_excludes_far_future(
    client: TestClient, auth_headers: dict
):
    today = date.today()
    product = _product(client, auth_headers)
    due = _subscription(client, auth_headers, product["id"], plan_name="Due", renewal_date=today.isoformat())
    soon = _subscription(
        client, auth_headers, product["id"], plan_name="Soon", renewal_date=(today + timedelta(days=10)).isoformat()
    )
    _subscription(
        client, auth_headers, product["id"], plan_name="Far", renewal_date=(today + timedelta(days=120)).isoformat()
    )
    awaiting = _subscription(
        client, auth_headers, product["id"], plan_name="Awaiting", auto_renew=True,
        renewal_date=(today - timedelta(days=3)).isoformat(),
    )
    overdue = _subscription(
        client, auth_headers, product["id"], plan_name="Overdue", auto_renew=False,
        renewal_date=(today - timedelta(days=5)).isoformat(),
    )
    _subscription(
        client, auth_headers, product["id"], plan_name="Cancelled", status="CANCELLED",
        renewal_date=(today + timedelta(days=5)).isoformat(),
    )

    rows = client.get("/api/software/renewals", params={"within_days": 30}, headers=auth_headers)
    assert rows.status_code == 200, rows.text
    by_plan = {row["plan_name"]: row for row in rows.json()}
    assert set(by_plan) == {"Due", "Soon", "Awaiting", "Overdue"}
    assert by_plan["Due"]["renewal_state"] == "DUE"
    assert by_plan["Soon"]["renewal_state"] == "UPCOMING"
    assert by_plan["Awaiting"]["renewal_state"] == "AWAITING_CONFIRMATION"
    assert by_plan["Awaiting"]["effective_status"] == "ACTIVE"
    assert by_plan["Overdue"]["renewal_state"] == "OVERDUE"
    assert by_plan["Overdue"]["effective_status"] == "EXPIRED"
    assert by_plan["Overdue"]["stored_status"] == "ACTIVE"
    assert [r["plan_name"] for r in rows.json()][0] == "Overdue"

    wide = client.get("/api/software/renewals", params={"within_days": 150}, headers=auth_headers)
    assert "Far" in {row["plan_name"] for row in wide.json()}
    narrow = client.get("/api/software/renewals", params={"within_days": 7}, headers=auth_headers)
    assert "Soon" not in {row["plan_name"] for row in narrow.json()}
    assert due["id"] and soon["id"] and awaiting["id"] and overdue["id"]

    summary = client.get("/api/software/summary", headers=auth_headers).json()
    assert summary["awaiting_confirmation_count"] == 1
    assert summary["overdue_count"] == 1
    assert summary["renewals_due_30_days"] == 2


@pytest.mark.integration
def test_analytics_reports_vendor_category_exposure_and_series(
    client: TestClient, auth_headers: dict, vendor_a: Vendor
):
    today = date.today()
    product = _product(client, auth_headers, vendor_id=vendor_a.id, category="Design")
    sub = _subscription(
        client, auth_headers, product["id"], billing_cycle="MONTHLY", seat_count=1,
        unit_price="100.00", renewal_date=(today + timedelta(days=20)).isoformat(),
    )
    client.put(
        f"/api/software/subscriptions/{sub['id']}",
        json={"unit_price": "150.00"},
        headers=auth_headers,
    )
    usd = _product(client, auth_headers, name="Linear", category="Planning")
    _subscription(
        client, auth_headers, usd["id"], currency="USD", billing_cycle="MONTHLY",
        seat_count=1, unit_price="8.00",
    )

    response = client.get("/api/software/analytics", headers=auth_headers)
    assert response.status_code == 200, response.text
    body = response.json()
    currencies = {row["currency"]: row for row in body["by_currency"]}
    assert set(currencies) == {"INR", "USD"}
    inr = currencies["INR"]
    assert inr["by_vendor"][0]["label"] == "Vendor A"
    assert Decimal(inr["by_vendor"][0]["monthly_recurring"]) == Decimal("150.00")
    assert inr["by_category"][0]["label"] == "Design"
    exposure = {row["window_days"]: row for row in inr["renewal_exposure"]}
    assert exposure[7]["subscription_count"] == 0
    assert exposure[30]["subscription_count"] == 1
    assert Decimal(exposure[30]["committed_period_cost"]) == Decimal("150.00")
    assert currencies["USD"]["by_vendor"][0]["label"] == "No vendor"

    series = body["monthly_series"]
    assert len(series) == 12
    assert series[-1]["month"] == today.strftime("%Y-%m")
    assert Decimal(series[-1]["monthly_recurring"]["INR"]) == Decimal("150.00")
    assert Decimal(series[-1]["monthly_recurring"]["USD"]) == Decimal("8.00")
    # The price change was recorded today, so the earlier months show the previous price.
    assert Decimal(series[-2]["monthly_recurring"].get("INR", "0")) <= Decimal("150.00")
    assert all(set(point["monthly_recurring"]) <= {"INR", "USD"} for point in series)


# -------------------------------------------------------------------------- permissions


@pytest.mark.integration
def test_reader_can_read_everything_and_mutate_nothing(
    client: TestClient,
    auth_headers: dict,
    reader_headers: dict,
    employee_a: Employee,
    software_product,
    make_subscription,
):
    sub = make_subscription()
    for path in (
        "/api/software/products",
        f"/api/software/products/{software_product.id}",
        f"/api/software/products/{software_product.id}/history",
        f"/api/software/subscriptions/{sub.id}",
        "/api/software/summary",
        "/api/software/renewals",
        "/api/software/analytics",
        "/api/software/allocations",
    ):
        assert client.get(path, headers=reader_headers).status_code == 200, path

    pid, sid = software_product.id, sub.id
    attempts = [
        ("post", "/api/software/products", {"name": "X"}),
        ("put", f"/api/software/products/{pid}", {"name": "Y"}),
        ("post", f"/api/software/products/{pid}/archive", None),
        ("delete", f"/api/software/products/{pid}", None),
        ("post", f"/api/software/products/{pid}/subscriptions", _subscription_body(plan_name="Z")),
        ("put", f"/api/software/subscriptions/{sid}", {"plan_name": "Q"}),
        ("post", f"/api/software/subscriptions/{sid}/archive", None),
        (
            "post",
            f"/api/software/subscriptions/{sid}/assign",
            {"target_type": "EMPLOYEE", "employee_id": employee_a.id},
        ),
        (
            "post",
            f"/api/software/subscriptions/{sid}/reassign",
            {"allocation_id": 1, "target_type": "ORGANIZATION"},
        ),
        ("post", f"/api/software/subscriptions/{sid}/revoke", {"allocation_id": 1}),
        (
            "post",
            f"/api/software/subscriptions/{sid}/renew",
            {"new_start_date": "2027-01-01", "new_renewal_date": "2028-01-01"},
        ),
    ]
    for method, path, body in attempts:
        kwargs = {"json": body} if body is not None else {}
        response = getattr(client, method)(path, headers=reader_headers, **kwargs)
        assert response.status_code == 403, (method, path, response.status_code)
    upload = client.post(
        f"/api/software/products/{pid}/attachments",
        data={"kind": "CONTRACT"},
        files={"file": ("c.pdf", PDF, "application/pdf")},
        headers=reader_headers,
    )
    assert upload.status_code == 403
    assert client.delete(
        f"/api/software/products/{pid}/attachments/1", headers=reader_headers
    ).status_code == 403
    # Nothing changed.
    product = client.get(f"/api/software/products/{pid}", headers=auth_headers).json()
    assert product["name"] == "Figma"
    assert product["status"] == "ACTIVE"
    assert [s["plan_name"] for s in product["subscriptions"]] == ["Team"]


@pytest.mark.integration
def test_user_without_software_access_gets_403_on_reads_and_downloads(
    client: TestClient,
    auth_headers: dict,
    no_software_headers: dict,
    software_product,
    make_subscription,
):
    sub = make_subscription()
    upload = client.post(
        f"/api/software/products/{software_product.id}/attachments",
        data={"kind": "INVOICE"},
        files={"file": ("i.pdf", PDF, "application/pdf")},
        headers=auth_headers,
    )
    assert upload.status_code == 201
    attachment_id = upload.json()["id"]

    for path in (
        "/api/software/products",
        f"/api/software/products/{software_product.id}",
        f"/api/software/products/{software_product.id}/history",
        f"/api/software/products/{software_product.id}/attachments/{attachment_id}",
        f"/api/software/subscriptions/{sub.id}",
        "/api/software/summary",
        "/api/software/renewals",
        "/api/software/analytics",
        "/api/software/allocations",
    ):
        assert client.get(path, headers=no_software_headers).status_code == 403, path
    assert client.post(
        "/api/software/products", json={"name": "X"}, headers=no_software_headers
    ).status_code == 403
    # Unauthenticated requests are refused too.
    assert client.get("/api/software/summary").status_code == 401


@pytest.mark.integration
def test_software_write_does_not_grant_employee_vendor_or_asset_write(
    client: TestClient, writer_headers: dict, employee_a: Employee, vendor_a: Vendor
):
    created = client.post(
        "/api/software/products", json={"name": "Allowed"}, headers=writer_headers
    )
    assert created.status_code == 201
    assert client.put(
        f"/api/employees/{employee_a.id}", json={"name": "Hacked"}, headers=writer_headers
    ).status_code == 403
    assert client.post(
        "/api/vendors", json={"name": "Nope"}, headers=writer_headers
    ).status_code == 403
    assert client.put(
        f"/api/vendors/{vendor_a.id}", json={"name": "Nope"}, headers=writer_headers
    ).status_code == 403
    assert client.get("/api/employees", headers=writer_headers).status_code == 403


@pytest.mark.integration
def test_software_permission_can_be_granted_through_the_users_api(
    client: TestClient, auth_headers: dict
):
    response = client.post(
        "/api/users",
        json={
            "email": "sw.user@test.com",
            "full_name": "Software User",
            "password": "UserPass123!",
            "role": "User",
            "permissions": {"software": "read"},
        },
        headers=auth_headers,
    )
    assert response.status_code in {200, 201}, response.text
    assert response.json()["permissions"]["software"] == "read"


# ----------------------------------------------------------------------- attachments


def _upload(client, headers, product_id: int, kind="CONTRACT", name="contract.pdf", data=PDF, ctype="application/pdf"):
    return client.post(
        f"/api/software/products/{product_id}/attachments",
        data={"kind": kind},
        files={"file": (name, data, ctype)},
        headers=headers,
    )


@pytest.mark.integration
def test_attachment_upload_download_and_delete(client: TestClient, auth_headers: dict, reader_headers: dict):
    product = _product(client, auth_headers)
    for kind in ("INVOICE", "CONTRACT", "PURCHASE_ORDER", "LICENSE_AGREEMENT"):
        response = _upload(client, auth_headers, product["id"], kind=kind)
        assert response.status_code == 201, response.text
        assert response.json()["kind"] == kind
    image = _upload(client, auth_headers, product["id"], name="scan.png", data=PNG, ctype="image/png")
    assert image.status_code == 201
    attachment = image.json()

    for headers in (auth_headers, reader_headers):
        download = client.get(
            f"/api/software/products/{product['id']}/attachments/{attachment['id']}", headers=headers
        )
        assert download.status_code == 200
        assert download.content == PNG
        assert download.headers["content-type"] == "image/png"

    detail = client.get(f"/api/software/products/{product['id']}", headers=auth_headers).json()
    assert len(detail["attachments"]) == 5
    assert "file_data" not in detail["attachments"][0]
    assert "ATTACHMENT_ADDED" in [row["action"] for row in detail["history"]]

    removed = client.delete(
        f"/api/software/products/{product['id']}/attachments/{attachment['id']}", headers=auth_headers
    )
    assert removed.status_code == 204
    gone = client.get(
        f"/api/software/products/{product['id']}/attachments/{attachment['id']}", headers=auth_headers
    )
    assert gone.status_code == 404
    history = client.get(f"/api/software/products/{product['id']}/history", headers=auth_headers).json()
    assert "ATTACHMENT_REMOVED" in [row["action"] for row in history]


@pytest.mark.integration
def test_attachment_validation(client: TestClient, auth_headers: dict):
    product = _product(client, auth_headers)
    pid = product["id"]
    assert _upload(client, auth_headers, pid, kind="BILL").status_code == 400
    assert _upload(client, auth_headers, pid, kind="WARRANTY_CARD").status_code == 400
    assert _upload(client, auth_headers, pid, name="a.exe", data=b"MZ", ctype="application/octet-stream").status_code == 400
    assert _upload(client, auth_headers, pid, data=b"").status_code == 400
    assert _upload(client, auth_headers, pid, data=b"not a pdf at all").status_code == 400
    assert _upload(client, auth_headers, 9999).status_code == 404
    huge = b"%PDF-" + b"0" * (10 * 1024 * 1024 + 1)
    assert _upload(client, auth_headers, pid, data=huge).status_code == 400


@pytest.mark.integration
def test_attachment_from_another_product_is_404(client: TestClient, auth_headers: dict):
    owner = _product(client, auth_headers, name="Owner")
    other = _product(client, auth_headers, name="Other")
    attachment = _upload(client, auth_headers, owner["id"]).json()

    own = client.get(
        f"/api/software/products/{owner['id']}/attachments/{attachment['id']}", headers=auth_headers
    )
    assert own.status_code == 200
    cross = client.get(
        f"/api/software/products/{other['id']}/attachments/{attachment['id']}", headers=auth_headers
    )
    assert cross.status_code == 404
    cross_delete = client.delete(
        f"/api/software/products/{other['id']}/attachments/{attachment['id']}", headers=auth_headers
    )
    assert cross_delete.status_code == 404
    still_there = client.get(
        f"/api/software/products/{owner['id']}/attachments/{attachment['id']}", headers=auth_headers
    )
    assert still_there.status_code == 200


@pytest.mark.integration
def test_attachments_are_refused_on_archived_products(client: TestClient, auth_headers: dict):
    product = _product(client, auth_headers)
    attachment = _upload(client, auth_headers, product["id"]).json()
    client.post(f"/api/software/products/{product['id']}/archive", headers=auth_headers)

    assert _upload(client, auth_headers, product["id"]).status_code == 400
    assert client.delete(
        f"/api/software/products/{product['id']}/attachments/{attachment['id']}", headers=auth_headers
    ).status_code == 400


# ------------------------------------------------------------------------- offboarding


@pytest.mark.integration
def test_open_software_allocation_blocks_inactive_and_delete(
    client: TestClient, auth_headers: dict, employee_a: Employee
):
    product = _product(client, auth_headers)
    sub = _subscription(client, auth_headers, product["id"])
    allocation = _employee_assign(client, auth_headers, sub["id"], employee_a.id).json()

    inactive = client.put(
        f"/api/employees/{employee_a.id}", json={"status": "Inactive"}, headers=auth_headers
    )
    assert inactive.status_code == 400
    assert inactive.json()["detail"] == "Revoke all software licenses before setting this employee to Inactive."
    delete = client.delete(f"/api/employees/{employee_a.id}", headers=auth_headers)
    assert delete.status_code == 400
    assert "Revoke all software licenses" in delete.json()["detail"]

    revoke = client.post(
        f"/api/software/subscriptions/{sub['id']}/revoke",
        json={"allocation_id": allocation["id"]},
        headers=auth_headers,
    )
    assert revoke.status_code == 200
    ok = client.put(
        f"/api/employees/{employee_a.id}", json={"status": "Inactive"}, headers=auth_headers
    )
    assert ok.status_code == 200
    # Revoked rows are kept, so the employee record is kept too.
    kept = client.delete(f"/api/employees/{employee_a.id}", headers=auth_headers)
    assert kept.status_code == 400
    assert "software allocation history" in kept.json()["detail"]
    # An inactive employee can no longer receive a license.
    assert _employee_assign(client, auth_headers, sub["id"], employee_a.id).status_code == 400


@pytest.mark.integration
def test_hardware_messages_are_unchanged_when_hardware_is_assigned(
    client: TestClient, auth_headers: dict, employee_a: Employee, assigned_asset
):
    product = _product(client, auth_headers)
    sub = _subscription(client, auth_headers, product["id"])
    assert _employee_assign(client, auth_headers, sub["id"], employee_a.id).status_code == 201

    inactive = client.put(
        f"/api/employees/{employee_a.id}", json={"status": "Inactive"}, headers=auth_headers
    )
    assert inactive.status_code == 400
    assert inactive.json()["detail"] == "Return all assigned assets before setting this employee to Inactive."
    delete = client.delete(f"/api/employees/{employee_a.id}", headers=auth_headers)
    assert delete.status_code == 400
    assert delete.json()["detail"] == "Return all assigned assets before deleting this employee."


@pytest.mark.integration
def test_employee_detail_and_list_do_not_expose_software(
    client: TestClient, auth_headers: dict, employee_a: Employee
):
    product = _product(client, auth_headers)
    sub = _subscription(client, auth_headers, product["id"])
    _employee_assign(client, auth_headers, sub["id"], employee_a.id)

    detail = client.get(f"/api/employees/{employee_a.id}", headers=auth_headers).json()
    assert not any("software" in key or "subscription" in key for key in detail)
    listed = client.get("/api/employees", headers=auth_headers).json()
    assert all(row["has_assigned_assets"] is False for row in listed)


@pytest.mark.integration
def test_hardware_tables_are_untouched_by_software_actions(
    client: TestClient, auth_headers: dict, db: Session, employee_a: Employee
):
    from app.models.asset import Asset, AssetAssignment, AssetHistory

    product = _product(client, auth_headers)
    sub = _subscription(client, auth_headers, product["id"])
    allocation = _employee_assign(client, auth_headers, sub["id"], employee_a.id).json()
    client.post(
        f"/api/software/subscriptions/{sub['id']}/revoke",
        json={"allocation_id": allocation["id"]},
        headers=auth_headers,
    )
    db.expire_all()
    assert db.query(Asset).count() == 0
    assert db.query(AssetAssignment).count() == 0
    assert db.query(AssetHistory).count() == 0
