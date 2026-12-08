"""AI expense monitoring (plan item 4): view-only dashboard over Software data."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy.orm import Session

from app.models.vendor import Vendor
from app.schemas.software import AllocationCreate, ProductCreate
from app.services import software as software_service
from app.services.software_allocations import allocate
from tests.fixtures.software import subscription_payload
from tests.fixtures.users import _login_headers


def _tool(db: Session, vendor: Vendor, name: str, category: str, department: str | None = None):
    return software_service.create_product(
        db,
        ProductCreate(name=name, vendor_id=vendor.id, category=category, department=department),
        "Admin User",
    )


def _plan(db: Session, product, **overrides):
    # The shared fixture renews on a fixed date. Keep the other plans well outside the 30-day window,
    # whatever today is, so only the plan a test sets up to renew soon shows up as due.
    overrides.setdefault("renewal_date", date.today() + timedelta(days=200))
    return software_service.create_subscription(db, product.id, subscription_payload(**overrides), "Admin User")


@pytest.fixture
def five_ai_tools(db: Session, vendor_a: Vendor):
    today = date.today()
    renew_soon = today + timedelta(days=10)
    chatgpt = _tool(db, vendor_a, "ChatGPT", "AI", "Engineering")
    sub = _plan(
        db,
        chatgpt,
        plan_name="Team",
        billing_cycle="MONTHLY",
        seat_count=10,
        unit_price=Decimal("2000"),
        start_date=today.replace(day=1),
        renewal_date=renew_soon,
        cost_owner_department="Marketing",
        onboarded_on=today,
    )
    allocate(db, sub.id, AllocationCreate(target_type="DEPARTMENT", department="Marketing", quantity=6), "Admin")

    claude = _tool(db, vendor_a, "Claude", "AI", "Engineering")
    sub = _plan(db, claude, plan_name="Team", billing_cycle="ANNUAL", seat_count=5, unit_price=Decimal("12000"))
    allocate(db, sub.id, AllocationCreate(target_type="DEPARTMENT", department="Engineering", quantity=5), "Admin")

    copilot = _tool(db, vendor_a, "Copilot", "ai ")
    _plan(
        db,
        copilot,
        plan_name="Business",
        billing_cycle="QUARTERLY",
        seat_count=3,
        unit_price=None,
        period_cost=Decimal("9000"),
    )

    midjourney = _tool(db, vendor_a, "Midjourney", "AI", "Design")
    _plan(
        db,
        midjourney,
        plan_name="Pro",
        license_model="ORGANIZATION",
        billing_cycle="ANNUAL",
        seat_count=None,
        unit_price=None,
        period_cost=Decimal("24000"),
    )

    perplexity = _tool(db, vendor_a, "Perplexity", "Artificial Intelligence", "Research")
    _plan(
        db,
        perplexity,
        plan_name="Org",
        license_model="ORGANIZATION",
        billing_cycle="MONTHLY",
        currency="USD",
        seat_count=None,
        unit_price=None,
        period_cost=Decimal("40"),
    )

    figma = _tool(db, vendor_a, "Figma", "Design", "Design")
    _plan(db, figma, plan_name="Org", seat_count=4, unit_price=Decimal("999"))


@pytest.mark.integration
def test_totals_match_a_manual_calculation(client: TestClient, auth_headers: dict, five_ai_tools):
    body = client.get("/api/ai-spend/summary", headers=auth_headers).json()
    inr = next(t for t in body["totals"] if t["currency"] == "INR")
    usd = next(t for t in body["totals"] if t["currency"] == "USD")
    # ChatGPT 20000/month + Claude 60000/12 + Copilot 9000/3 + Midjourney 24000/12
    assert Decimal(inr["monthly"]) == Decimal("30000")
    assert Decimal(inr["annual"]) == Decimal("360000")
    # ChatGPT 4 unused x 2000 + Copilot 3 unused x 1000
    assert Decimal(inr["possible_saving_monthly"]) == Decimal("11000")
    assert Decimal(usd["monthly"]) == Decimal("40")
    assert body["active_tools"] == 5  # Figma is Design, not AI
    assert body["tools_added_this_month"] >= 1
    assert body["seats_bought"] == 18
    assert body["seats_used"] == 11
    assert body["unused_seats"] == 7
    assert body["renewals_due_30_days"] == 1


@pytest.mark.integration
def test_breakdowns_by_tool_department_and_trend(client: TestClient, auth_headers: dict, five_ai_tools):
    tools = client.get("/api/ai-spend/by-tool", headers=auth_headers).json()
    chatgpt = next(t for t in tools if t["product_name"] == "ChatGPT")
    assert chatgpt["departments"] == ["Marketing"]
    assert (chatgpt["seats_bought"], chatgpt["seats_used"], chatgpt["unused_seats"]) == (10, 6, 4)
    assert Decimal(chatgpt["possible_saving_monthly"]) == Decimal("8000")
    assert "Figma" not in {t["product_name"] for t in tools}

    departments = client.get("/api/ai-spend/by-department", headers=auth_headers).json()
    labels = {(d["department"], d["currency"]) for d in departments}
    assert ("Marketing", "INR") in labels
    assert ("Unassigned", "INR") in labels  # Copilot has no department
    assert ("Research", "USD") in labels

    trend = client.get("/api/ai-spend/trend", headers=auth_headers).json()
    assert len(trend) == 12
    assert Decimal(trend[-1]["monthly_by_currency"]["INR"]) == Decimal("30000")

    renewals = client.get("/api/ai-spend/renewals", headers=auth_headers).json()
    assert [r["product_name"] for r in renewals] == ["ChatGPT"]


@pytest.mark.integration
def test_yearly_totals_do_not_lose_paise_to_monthly_rounding(
    client: TestClient, auth_headers: dict, vendor_a: Vendor, db: Session
):
    # Each plan costs 40,000 a year, which rounds to 3,333.33 a month.
    yearly = _tool(db, vendor_a, "Yearly Tool", "AI", "Development")
    yearly_plan = _plan(
        db, yearly, billing_cycle="ANNUAL", seat_count=4, unit_price=None, period_cost=Decimal("40000")
    )
    quarterly = _tool(db, vendor_a, "Quarterly Tool", "AI", "Development")
    _plan(db, quarterly, billing_cycle="QUARTERLY", seat_count=4, unit_price=None, period_cost=Decimal("10000"))

    detail = client.get(f"/api/software/products/{yearly.id}", headers=auth_headers).json()
    sub = next(s for s in detail["subscriptions"] if s["id"] == yearly_plan.id)
    assert Decimal(sub["monthly_recurring"]) == Decimal("3333.33")
    assert Decimal(sub["annualized_recurring"]) == Decimal("40000.00")

    inr = next(t for t in client.get("/api/ai-spend/summary", headers=auth_headers).json()["totals"] if t["currency"] == "INR")
    assert Decimal(inr["monthly"]) == Decimal("6666.66")
    assert Decimal(inr["annual"]) == Decimal("80000.00")
    tools = client.get("/api/ai-spend/by-tool", headers=auth_headers).json()
    assert {t["product_name"]: Decimal(t["annual_cost"]) for t in tools} == {
        "Yearly Tool": Decimal("40000.00"),
        "Quarterly Tool": Decimal("40000.00"),
    }
    departments = client.get("/api/ai-spend/by-department", headers=auth_headers).json()
    development = next(d for d in departments if d["department"] == "Development")
    assert Decimal(development["annual_cost"]) == Decimal("80000.00")


@pytest.mark.integration
def test_new_ai_tool_appears_immediately(client: TestClient, auth_headers: dict, vendor_a: Vendor, db: Session):
    before = client.get("/api/ai-spend/summary", headers=auth_headers).json()["active_tools"]
    product = client.post(
        "/api/software/products",
        headers=auth_headers,
        json={"name": "Gemini", "vendor_id": vendor_a.id, "category": "AI"},
    ).json()
    created = client.post(
        f"/api/software/products/{product['id']}/subscriptions",
        headers=auth_headers,
        json={
            "plan_name": "Business",
            "license_model": "PER_USER",
            "billing_cycle": "MONTHLY",
            "seat_count": 2,
            "unit_price": "1500",
            "start_date": date.today().isoformat(),
        },
    )
    assert created.status_code == 201, created.text
    after = client.get("/api/ai-spend/summary", headers=auth_headers).json()
    assert after["active_tools"] == before + 1


@pytest.mark.integration
def test_view_only_accounts_see_the_dashboard_and_cannot_write(
    client: TestClient, user_with_permissions, five_ai_tools, available_asset
):
    user_with_permissions(email="accounts@test.com", permissions={"ai_spend": "read", "software": "read"})
    viewer = _login_headers(client, "accounts@test.com", "UserPass123!")
    assert client.get("/api/ai-spend/summary", headers=viewer).status_code == 200
    assert client.get("/api/ai-spend/export", headers=viewer).status_code == 200
    assert client.post("/api/software/products", headers=viewer, json={"name": "X"}).status_code == 403
    assert client.put(f"/api/assets/{available_asset.id}", headers=viewer, json={}).status_code == 403
    assert client.get("/api/assets", headers=viewer).status_code == 403


@pytest.mark.integration
def test_dashboard_needs_ai_spend_access(client: TestClient, user_with_permissions):
    user_with_permissions(email="it@test.com", permissions={"software": "write"})
    it = _login_headers(client, "it@test.com", "UserPass123!")
    assert client.get("/api/ai-spend/summary", headers=it).status_code == 403


@pytest.mark.integration
def test_excel_export_has_every_section(client: TestClient, auth_headers: dict, five_ai_tools):
    response = client.get("/api/ai-spend/export", headers=auth_headers)
    assert response.status_code == 200
    book = load_workbook(BytesIO(response.content))
    assert book.sheetnames == [
        "Summary",
        "By tool",
        "By department",
        "Renewals (30 days)",
        "Monthly trend",
        "Usage and API",
        "One-time charges",
        "Not counted yet",
        "Alerts",
    ]
    tools = [row[0].value for row in book["By tool"].iter_rows(min_row=2)]
    assert "ChatGPT" in tools and "Figma" not in tools


@pytest.mark.unit
def test_ai_spend_module_is_never_granted_write():
    from app.core.access import normalize_permissions

    assert normalize_permissions({"ai_spend": "write", "software": "read"}) == {
        "ai_spend": "read",
        "software": "read",
    }
