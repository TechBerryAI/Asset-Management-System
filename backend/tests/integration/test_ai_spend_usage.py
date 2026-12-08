"""Task 4: usage ledger for usage-based plans, and the final AI spend business rules.

Rules under test (confirmed by the business):
- contracted (fixed recurring) and actual-this-month are separate figures
- usage / API spend comes from monthly entries; a budget is shown apart and never added
- one-time purchases are listed apart from the monthly figure
- only Active and Renewing plans count; trial, pending and suspended are listed apart
- the trend keeps cancelled / expired / archived plans in the months before they ended
- IT Admin and Operations record usage; Accounts can only read
- alerts are computed on screen: renewals, new tools, unused seats, budget exceeded, usage missing
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.access import department_permissions
from app.models.software import SoftwareHistory, SoftwareSubscription, SoftwareUsageEntry
from app.models.vendor import Vendor
from app.schemas.software import ProductCreate, SubscriptionUpdate
from app.services import software as software_service
from tests.fixtures.software import subscription_payload
from tests.fixtures.users import _login_headers
from tests.integration.test_ai_spend import five_ai_tools  # noqa: F401  (fixture)


def _shift(day: date, months: int) -> date:
    """The first day of the month `months` away from `day`'s month."""
    index = day.year * 12 + (day.month - 1) + months
    return date(index // 12, index % 12 + 1, 1)


def _key(day: date) -> str:
    return day.strftime("%Y-%m")


def _tool(db: Session, vendor: Vendor, name: str, department: str | None = "Engineering", category: str = "AI"):
    return software_service.create_product(
        db, ProductCreate(name=name, vendor_id=vendor.id, category=category, department=department), "Admin User"
    )


def _plan(db: Session, product, **overrides) -> SoftwareSubscription:
    """A fixed monthly 1,000 plan unless told otherwise, renewing well outside the 30-day window."""
    values = dict(
        plan_name="Org",
        license_model="ORGANIZATION",
        billing_cycle="MONTHLY",
        seat_count=None,
        unit_price=None,
        period_cost=Decimal("1000"),
        start_date=_shift(date.today(), -3),
        renewal_date=date.today() + timedelta(days=200),
    )
    values.update(overrides)
    return software_service.create_subscription(db, product.id, subscription_payload(**values), "Admin User")


def _usage_plan(db: Session, product, **overrides) -> SoftwareSubscription:
    values = dict(
        plan_name="Pay as you go",
        license_model="USAGE",
        billing_cycle="USAGE",
        currency="USD",
        period_cost=None,
        renewal_date=None,
    )
    values.update(overrides)
    return _plan(db, product, **values)


def _put(client: TestClient, headers: dict, plan_id: int, month: date | str, amount: str, **extra):
    label = month if isinstance(month, str) else _key(month)
    return client.put(
        f"/api/software/subscriptions/{plan_id}/usage/{label}", headers=headers, json={"amount": amount, **extra}
    )


def _totals(client: TestClient, headers: dict, currency: str) -> dict:
    body = client.get("/api/ai-spend/summary", headers=headers).json()
    return next((t for t in body["totals"] if t["currency"] == currency), {})


def _d(value) -> Decimal:
    return Decimal(str(value))


# ------------------------------------------------------------------------------ the ledger


@pytest.mark.integration
def test_usage_can_be_recorded_corrected_and_removed_and_every_step_is_kept(
    client: TestClient, auth_headers: dict, vendor_a: Vendor, db: Session
):
    plan = _usage_plan(db, _tool(db, vendor_a, "OpenAI API"))
    this_month, last_month = _shift(date.today(), 0), _shift(date.today(), -1)

    created = _put(client, auth_headers, plan.id, this_month, "200.50", note="Invoice INV-1")
    assert created.status_code == 200, created.text
    body = created.json()
    assert (body["month"], body["currency"], body["note"]) == (_key(this_month), "USD", "Invoice INV-1")
    assert _d(body["amount"]) == _d("200.50")
    db.expire_all()
    assert db.get(SoftwareSubscription, plan.id).current_period_spend == _d("200.50")  # the plan's current spend follows

    # Saving the same figures again records nothing new.
    assert _put(client, auth_headers, plan.id, this_month, "200.50", note="Invoice INV-1").status_code == 200
    # A correction replaces the month's entry; it never adds a second one.
    fixed = _put(client, auth_headers, plan.id, this_month, "250", note="Invoice INV-1")
    assert fixed.status_code == 200 and _d(fixed.json()["amount"]) == _d("250")
    # An older month leaves the plan's current spend alone.
    assert _put(client, auth_headers, plan.id, last_month, "100").status_code == 200

    listed = client.get(f"/api/software/subscriptions/{plan.id}/usage", headers=auth_headers).json()
    assert [(row["month"], _d(row["amount"])) for row in listed] == [(_key(this_month), _d("250")), (_key(last_month), _d("100"))]
    db.expire_all()
    assert db.get(SoftwareSubscription, plan.id).current_period_spend == _d("250")

    def descriptions() -> list[str]:
        db.expire_all()
        rows = (
            db.query(SoftwareHistory)
            .filter(SoftwareHistory.subscription_id == plan.id, SoftwareHistory.action == "UPDATED")
            .order_by(SoftwareHistory.id)
            .all()
        )
        return [row.description for row in rows]

    steps = descriptions()
    assert len(steps) == 3
    assert "Recorded USD 200.50 of usage" in steps[0]
    assert "Corrected usage" in steps[1] and "USD 200.50 to USD 250.00" in steps[1]
    assert "Recorded USD 100.00" in steps[2]

    removed = client.delete(f"/api/software/subscriptions/{plan.id}/usage/{_key(this_month)}", headers=auth_headers)
    assert removed.status_code == 204
    assert "Removed" in descriptions()[-1]
    db.expire_all()
    assert db.get(SoftwareSubscription, plan.id).current_period_spend is None
    assert db.query(SoftwareUsageEntry).filter_by(subscription_id=plan.id).count() == 1
    assert client.delete(f"/api/software/subscriptions/{plan.id}/usage/{_key(this_month)}", headers=auth_headers).status_code == 404


@pytest.mark.integration
def test_a_plans_currency_cannot_change_while_usage_is_recorded_in_it(
    client: TestClient, auth_headers: dict, vendor_a: Vendor, db: Session
):
    plan = _usage_plan(db, _tool(db, vendor_a, "OpenAI API"))  # billed in USD
    this_month = _shift(date.today(), 0)
    assert _put(client, auth_headers, plan.id, this_month, "150").status_code == 200
    url = f"/api/software/subscriptions/{plan.id}"

    # The recorded dollars would otherwise be shown as rupees: refused, and nothing moves.
    refused = client.put(url, headers=auth_headers, json={"currency": "INR"})
    assert refused.status_code == 400 and "Currency cannot be changed" in refused.json()["detail"]
    db.expire_all()
    assert db.get(SoftwareSubscription, plan.id).currency == "USD"
    assert _d(_totals(client, auth_headers, "USD")["usage_this_month"]) == _d("150")
    assert _totals(client, auth_headers, "INR") == {}

    # The same currency (any case) is not a change, and other edits still work.
    assert client.put(url, headers=auth_headers, json={"currency": "usd", "notes": "Billed monthly"}).status_code == 200

    # Once the entries are removed the currency can be changed.
    assert client.delete(f"{url}/usage/{_key(this_month)}", headers=auth_headers).status_code == 204
    assert client.put(url, headers=auth_headers, json={"currency": "INR"}).status_code == 200


@pytest.mark.integration
def test_a_cancelled_usage_plan_can_still_take_its_final_bills_and_a_plan_can_start_mid_month(
    client: TestClient, auth_headers: dict, vendor_a: Vendor, db: Session
):
    today = date.today()
    tool = _tool(db, vendor_a, "OpenAI API")
    plan = _usage_plan(db, tool, start_date=_shift(today, -3) + timedelta(days=14))  # starts on the 15th
    software_service.update_subscription(
        db,
        plan.id,
        SubscriptionUpdate(status="CANCELLED", cancellation_effective_date=_shift(today, -1) - timedelta(days=1)),
        "Admin User",
    )

    # Archived plans are refused, cancelled ones are not: the last invoice often arrives after cancelling.
    final_bill = _put(client, auth_headers, plan.id, _shift(today, -1), "75")
    assert final_bill.status_code == 200, final_bill.text
    # The month the plan started in is allowed even though it started part-way through.
    assert _put(client, auth_headers, plan.id, _shift(today, -3), "20").status_code == 200
    assert _put(client, auth_headers, plan.id, _shift(today, -4), "5").status_code == 400  # before the plan existed

    rows = client.get("/api/ai-spend/usage", headers=auth_headers).json()
    assert [(r["plan_name"], r["status"], _d(r["last_month"])) for r in rows] == [("Pay as you go", "CANCELLED", _d("75"))]


@pytest.mark.integration
def test_usage_that_makes_no_sense_is_refused(client: TestClient, auth_headers: dict, vendor_a: Vendor, db: Session):
    tool = _tool(db, vendor_a, "OpenAI API")
    plan = _usage_plan(db, tool)  # starts three months ago
    seats = _plan(db, _tool(db, vendor_a, "ChatGPT"), license_model="PER_USER", seat_count=3, unit_price=Decimal("500"), period_cost=None)
    this_month = _shift(date.today(), 0)

    refused = _put(client, auth_headers, seats.id, this_month, "10")
    assert refused.status_code == 400 and "usage-based plan" in refused.json()["detail"]

    cases = [
        (_shift(date.today(), 1), "5", {}, "future month"),
        (_shift(date.today(), -6), "5", {}, "before the plan started"),
        ("2026-13", "5", {}, "Month must look like"),
        ("26-11", "5", {}, "Month must look like"),
        (this_month, "-1", {}, "cannot be negative"),
        (this_month, "10000000000", {}, "too large"),
        (this_month, "5", {"currency": "INR"}, "plan's currency (USD)"),
        (this_month, "5", {"note": "key sk-live1234567890abcd"}, "secret"),
    ]
    for month, amount, extra, expected in cases:
        response = _put(client, auth_headers, plan.id, month, amount, **extra)
        assert response.status_code == 400, (month, response.text)
        assert expected in response.json()["detail"], (month, response.json())

    assert _put(client, auth_headers, plan.id, this_month, "5", currency="usd").status_code == 200  # same currency, any case
    assert _put(client, auth_headers, 999999, this_month, "5").status_code == 404

    software_service.archive_subscription(db, plan.id, "Admin User")
    archived = _put(client, auth_headers, plan.id, this_month, "6")
    assert archived.status_code == 400 and "archived" in archived.json()["detail"]
    assert db.query(SoftwareUsageEntry).filter_by(subscription_id=plan.id).count() == 1  # only the one valid entry


@pytest.mark.integration
def test_it_admin_and_operations_record_usage_and_accounts_can_only_read(
    client: TestClient, user_with_permissions, vendor_a: Vendor, db: Session
):
    # The department defaults are the business rule: IT Admin and Operations write, Accounts reads.
    assert department_permissions("IT Admin")["software"] == "write"
    assert department_permissions("Operations")["software"] == "write"
    assert department_permissions("Accounts")["software"] == "read"
    assert department_permissions("Accounts")["ai_spend"] == "read"

    plan = _usage_plan(db, _tool(db, vendor_a, "OpenAI API"))
    this_month = _shift(date.today(), 0)
    for email, department in (("it@test.com", "IT Admin"), ("ops@test.com", "Operations"), ("acc@test.com", "Accounts")):
        user_with_permissions(email=email, permissions=department_permissions(department))
    headers = {email: _login_headers(client, email, "UserPass123!") for email in ("it@test.com", "ops@test.com", "acc@test.com")}

    assert _put(client, headers["it@test.com"], plan.id, this_month, "10").status_code == 200
    assert _put(client, headers["ops@test.com"], plan.id, this_month, "20").status_code == 200

    accounts = headers["acc@test.com"]
    assert client.get(f"/api/software/subscriptions/{plan.id}/usage", headers=accounts).status_code == 200
    assert _put(client, accounts, plan.id, this_month, "30").status_code == 403
    assert client.delete(f"/api/software/subscriptions/{plan.id}/usage/{_key(this_month)}", headers=accounts).status_code == 403
    db.expire_all()
    assert db.query(SoftwareUsageEntry).filter_by(subscription_id=plan.id).one().amount == _d("20")

    # A user who may only see AI spend still cannot open the entries behind it.
    user_with_permissions(email="viewer@test.com", permissions={"ai_spend": "read"})
    viewer = _login_headers(client, "viewer@test.com", "UserPass123!")
    assert client.get("/api/ai-spend/usage", headers=viewer).status_code == 200
    assert client.get(f"/api/software/subscriptions/{plan.id}/usage", headers=viewer).status_code == 403


@pytest.mark.integration
def test_usage_entries_use_the_software_module_permission_and_add_no_new_grant(
    client: TestClient, auth_headers: dict, vendor_a: Vendor, db: Session
):
    """Decision 12, checked through real accounts: an Admin creates each one with a department.

    PUT and DELETE need write access to the Software module, the same check as every other Software
    write route (add or edit a plan, archive, reassign seats). Nothing usage-specific was added.
    The Admin role passes because the Admin role already writes every module (`can_write` in
    core/access.py); that is the rule for the whole application, not a grant made for usage entries.
    The Admin role is not the IT Admin department: everyone else is let in by their saved Software permission.
    """
    from types import SimpleNamespace

    from app.core.access import MODULES, can_write

    plan = _usage_plan(db, _tool(db, vendor_a, "OpenAI API"))
    month = _key(_shift(date.today(), 0))
    password = "UserPass123!"

    def sign_in(email: str, **fields) -> dict:
        created = client.post(
            "/api/users", headers=auth_headers, json={"email": email, "full_name": "Test Person", "password": password, **fields}
        )
        assert created.status_code == 201, created.text
        return _login_headers(client, email, password)

    def attempt(headers: dict | None) -> tuple[int, int, int]:
        """The status codes for one caller reading, recording and removing a month of usage."""
        h = headers or {}
        return (
            client.get(f"/api/software/subscriptions/{plan.id}/usage", headers=h).status_code,
            client.put(f"/api/software/subscriptions/{plan.id}/usage/{month}", headers=h, json={"amount": "10"}).status_code,
            client.delete(f"/api/software/subscriptions/{plan.id}/usage/{month}", headers=h).status_code,
        )

    writes = (200, 200, 204)
    reads_only = (200, 403, 403)
    nothing = (403, 403, 403)
    cases = {
        # The approved rule.
        "IT Admin department": (sign_in("it@test.com", department="IT Admin"), writes),
        "Operations department": (sign_in("ops@test.com", department="Operations"), writes),
        "Accounts department": (sign_in("acc@test.com", department="Accounts"), reads_only),
        # No write access for anyone else.
        "HR department": (sign_in("hr@test.com", department="HR"), nothing),
        "no department, no access": (sign_in("none@test.com"), nothing),
        "can only view AI spend": (sign_in("view@test.com", permissions={"ai_spend": "read"}), nothing),
        # The department name does not decide it; the saved Software permission does.
        "IT Admin department reduced to read": (
            sign_in("it.ro@test.com", department="IT Admin", permissions={"software": "read"}),
            reads_only,
        ),
        "not signed in": (None, (401, 401, 401)),
        # The Admin role writes every module already: inherited, in any department or none.
        "Admin role, no department": (sign_in("root@test.com", role="Admin"), writes),
        "Admin role, Accounts department": (sign_in("root.acc@test.com", role="Admin", department="Accounts"), writes),
    }
    for label, (headers, expected) in cases.items():
        assert attempt(headers) == expected, label
        db.expire_all()
        assert db.query(SoftwareUsageEntry).count() == 0, label  # every allowed record was removed, no refused one wrote

    # Pin the architecture the Admin case relies on: the Admin role writes every module, not only this one.
    admin = SimpleNamespace(role="Admin", permissions={}, is_active=True)
    assert all(can_write(admin, module) for module in MODULES)
    # A User with the Software write permission, in no department, is allowed too: the permission is what counts.
    assert attempt(sign_in("perm@test.com", permissions={"software": "write"})) == writes


# ------------------------------------------------------------------------ the AI spend rules


@pytest.mark.integration
def test_the_three_measures_stay_separate_and_the_combined_total_is_only_their_sum(
    client: TestClient, auth_headers: dict, vendor_a: Vendor, db: Session
):
    today = date.today()
    _plan(db, _tool(db, vendor_a, "ChatGPT", "Marketing"), plan_name="Team", currency="INR", period_cost=Decimal("1200"))
    api_plan = _usage_plan(db, _tool(db, vendor_a, "OpenAI API"), currency="INR", budget_amount=Decimal("9000"))
    _plan(
        db, _tool(db, vendor_a, "Credits", "Design"), plan_name="Top-up", currency="INR", billing_cycle="ONE_TIME",
        period_cost=Decimal("700"), start_date=today, renewal_date=None,
    )

    def inr() -> dict:
        return _totals(client, auth_headers, "INR")

    def trend_now() -> dict:
        points = client.get("/api/ai-spend/trend", headers=auth_headers).json()
        return next(p for p in points if p["month"] == _key(today))

    # Nothing recorded for the usage plan: its 9,000 budget is in none of the figures.
    start = inr()
    assert _d(start["monthly"]) == _d("1200") and _d(start["annual"]) == _d("14400")
    assert _d(start["usage_this_month"]) == 0 and _d(start["usage_budget_not_reported"]) == _d("9000")
    assert _d(start["one_time_this_month"]) == _d("700")
    assert _d(start["combined_this_month"]) == _d("1900")

    # Recording usage moves the usage figure and the combined total, and nothing else.
    assert _put(client, auth_headers, api_plan.id, today, "350").status_code == 200
    recorded = inr()
    assert _d(recorded["monthly"]) == _d("1200") and _d(recorded["annual"]) == _d("14400")  # contracted untouched
    assert _d(recorded["usage_this_month"]) == _d("350") and _d(recorded["usage_budget_not_reported"]) == 0
    assert _d(recorded["one_time_this_month"]) == _d("700") and _d(recorded["one_time_this_year"]) == _d("700")
    assert _d(recorded["combined_this_month"]) == _d("2250")  # 1,200 + 350 + 700
    assert "actual_this_month" not in recorded  # the sum is not called "actual"

    # The same three measures stay separate everywhere the figures are listed.
    tools = {t["product_name"]: t for t in client.get("/api/ai-spend/by-tool", headers=auth_headers).json()}
    assert (_d(tools["ChatGPT"]["monthly_cost"]), _d(tools["ChatGPT"]["usage_this_month"])) == (_d("1200"), 0)
    assert (_d(tools["OpenAI API"]["monthly_cost"]), _d(tools["OpenAI API"]["usage_this_month"])) == (0, _d("350"))
    now = trend_now()
    assert _d(now["monthly_by_currency"]["INR"]) == _d("1200")
    assert _d(now["usage_by_currency"]["INR"]) == _d("350")
    assert _d(now["one_time_by_currency"]["INR"]) == _d("700")

    # A correction changes only usage and the sum; removing the entry takes the budget back out of the figures.
    assert _put(client, auth_headers, api_plan.id, today, "1000").status_code == 200
    assert (_d(inr()["monthly"]), _d(inr()["usage_this_month"]), _d(inr()["combined_this_month"])) == (_d("1200"), _d("1000"), _d("2900"))
    assert client.delete(f"/api/software/subscriptions/{api_plan.id}/usage/{_key(today)}", headers=auth_headers).status_code == 204
    removed = inr()
    assert _d(removed["usage_this_month"]) == 0 and _d(removed["usage_budget_not_reported"]) == _d("9000")
    assert _d(removed["combined_this_month"]) == _d("1900") and _d(removed["monthly"]) == _d("1200")


@pytest.mark.integration
def test_contracted_usage_and_one_time_are_separate_and_the_combined_total_adds_them_up(
    client: TestClient, auth_headers: dict, vendor_a: Vendor, db: Session
):
    today = date.today()
    chatgpt = _tool(db, vendor_a, "ChatGPT", "Marketing")
    _plan(db, chatgpt, plan_name="Team", license_model="PER_USER", seat_count=10, unit_price=Decimal("2000"), period_cost=None)
    _plan(db, chatgpt, plan_name="Unpriced", period_cost=None, start_date=_shift(today, -2))

    api = _tool(db, vendor_a, "OpenAI API", "Engineering")
    api_plan = _usage_plan(db, api, cost_owner_department="Research")
    assert _put(client, auth_headers, api_plan.id, today, "150").status_code == 200

    credits = _tool(db, vendor_a, "Midjourney credits", "Design")
    _plan(db, credits, plan_name="Top-up", billing_cycle="ONE_TIME", period_cost=Decimal("5000"), start_date=today, renewal_date=None)
    _plan(db, credits, plan_name="Last year", billing_cycle="ONE_TIME", period_cost=Decimal("3000"), start_date=date(today.year - 1, 6, 15), renewal_date=None)

    inr, usd = _totals(client, auth_headers, "INR"), _totals(client, auth_headers, "USD")
    assert _d(inr["monthly"]) == _d("20000") and _d(inr["annual"]) == _d("240000")  # one-time and usage are not in it
    assert _d(inr["one_time_this_month"]) == _d("5000") and _d(inr["one_time_this_year"]) == _d("5000")
    assert _d(inr["usage_this_month"]) == 0
    assert _d(inr["combined_this_month"]) == _d("25000")  # reference sum: contracted + one-time bought this month
    assert inr["unpriced_plans"] == 1  # only the fixed plan with no price; usage and one-time plans are priced another way
    assert _d(usd["usage_this_month"]) == _d("150") and _d(usd["monthly"]) == 0 and _d(usd["combined_this_month"]) == _d("150")
    assert usd["unpriced_plans"] == 0
    summary = client.get("/api/ai-spend/summary", headers=auth_headers).json()
    assert summary["usage_plans"] == 1 and summary["active_tools"] == 3

    one_time = client.get("/api/ai-spend/one-time", headers=auth_headers).json()
    assert [(r["plan_name"], _d(r["amount"]), r["charged_on"]) for r in one_time] == [
        ("Top-up", _d("5000"), today.isoformat()),
        ("Last year", _d("3000"), date(today.year - 1, 6, 15).isoformat()),
    ]

    tools = {t["product_name"]: t for t in client.get("/api/ai-spend/by-tool", headers=auth_headers).json()}
    assert _d(tools["OpenAI API"]["usage_this_month"]) == _d("150") and _d(tools["OpenAI API"]["monthly_cost"]) == 0
    assert _d(tools["ChatGPT"]["usage_this_month"]) == 0
    departments = client.get("/api/ai-spend/by-department", headers=auth_headers).json()
    research = next(d for d in departments if d["department"] == "Research")
    assert research["currency"] == "USD" and _d(research["usage_this_month"]) == _d("150")  # the plan's cost-owner department


@pytest.mark.integration
def test_a_budget_is_shown_apart_and_never_added_to_actual_spend(
    client: TestClient, auth_headers: dict, vendor_a: Vendor, db: Session
):
    plan = _usage_plan(db, _tool(db, vendor_a, "OpenAI API"), budget_amount=Decimal("300"))

    before = _totals(client, auth_headers, "USD")
    assert _d(before["usage_budget_not_reported"]) == _d("300") and _d(before["usage_this_month"]) == 0
    assert _d(before["combined_this_month"]) == 0  # a budget is in none of the figures
    row = client.get("/api/ai-spend/usage", headers=auth_headers).json()[0]
    assert (row["basis"], row["over_budget"], row["this_month"]) == ("BUDGET", False, None)

    assert _put(client, auth_headers, plan.id, date.today(), "120").status_code == 200
    reported = _totals(client, auth_headers, "USD")
    assert _d(reported["usage_this_month"]) == _d("120") and _d(reported["usage_budget_not_reported"]) == 0
    assert client.get("/api/ai-spend/usage", headers=auth_headers).json()[0]["basis"] == "ACTUAL"

    assert _put(client, auth_headers, plan.id, date.today(), "350").status_code == 200
    row = client.get("/api/ai-spend/usage", headers=auth_headers).json()[0]
    assert row["over_budget"] is True and _d(row["budget_monthly"]) == _d("300")
    over = [a for a in client.get("/api/ai-spend/alerts", headers=auth_headers).json() if a["kind"] == "BUDGET_EXCEEDED"]
    assert len(over) == 1 and over[0]["severity"] == "critical" and _d(over[0]["amount"]) == _d("50")


@pytest.mark.integration
def test_only_active_and_renewing_plans_count_and_the_rest_are_listed_apart(
    client: TestClient, auth_headers: dict, vendor_a: Vendor, db: Session
):
    tool = _tool(db, vendor_a, "Gemini")
    soon = date.today() + timedelta(days=10)
    _plan(db, tool, plan_name="Active")
    _plan(db, tool, plan_name="Renewing", status="RENEWING")
    _plan(db, tool, plan_name="Trial", status="TRIAL", trial_end_date=soon)
    _plan(db, tool, plan_name="Pending", status="PENDING")
    _plan(db, tool, plan_name="Suspended", status="SUSPENDED")

    summary = client.get("/api/ai-spend/summary", headers=auth_headers).json()
    assert _d(_totals(client, auth_headers, "INR")["monthly"]) == _d("2000")
    assert (summary["active_plans"], summary["not_counted_plans"], summary["active_tools"]) == (2, 3, 1)

    rows = client.get("/api/ai-spend/not-counted", headers=auth_headers).json()
    assert {r["plan_name"]: r["status"] for r in rows} == {"Trial": "TRIAL", "Pending": "PENDING", "Suspended": "SUSPENDED"}
    assert all(_d(r["monthly_cost"]) == _d("1000") and r["reason"] for r in rows)
    trial = next(r for r in rows if r["plan_name"] == "Trial")
    assert trial["trial_end_date"] == soon.isoformat()
    assert _d(client.get("/api/ai-spend/by-tool", headers=auth_headers).json()[0]["monthly_cost"]) == _d("2000")


@pytest.mark.integration
def test_the_trend_keeps_cancelled_expired_and_archived_plans_in_the_months_before_they_ended(
    client: TestClient, auth_headers: dict, vendor_a: Vendor, db: Session
):
    today = date.today()
    tool = _tool(db, vendor_a, "Copilot")

    cancelled = _plan(db, tool, plan_name="Cancelled", start_date=_shift(today, -4), period_cost=Decimal("1000"))
    ends = _shift(today, -1) - timedelta(days=1)  # last day of the month before last
    software_service.update_subscription(
        db, cancelled.id, SubscriptionUpdate(status="CANCELLED", cancellation_effective_date=ends), "Admin User"
    )

    expired = _plan(
        db,
        tool,
        plan_name="Expired",
        start_date=_shift(today, -5),
        renewal_date=_shift(today, -2) + timedelta(days=13),
        period_cost=Decimal("200"),
    )
    archived = _plan(db, tool, plan_name="Archived", start_date=_shift(today, -3), period_cost=Decimal("30"))
    software_service.archive_subscription(db, archived.id, "Admin User")
    _plan(db, tool, plan_name="Trial", status="TRIAL", trial_end_date=today + timedelta(days=5), period_cost=Decimal("9000"))
    _plan(db, tool, plan_name="Live", start_date=_shift(today, -1), period_cost=Decimal("4"))
    assert expired.id and archived.id

    trend = {p["month"]: p["monthly_by_currency"].get("INR") for p in client.get("/api/ai-spend/trend", headers=auth_headers).json()}
    inr = lambda offset: _d(trend[_key(_shift(today, offset))] or 0)  # noqa: E731
    assert inr(-6) == 0
    assert inr(-5) == _d("200")  # the expired plan's first month
    assert inr(-4) == _d("1200")  # + cancelled
    assert inr(-3) == _d("1230")  # + archived
    assert inr(-2) == _d("1030")  # the expired plan ended mid-month; the cancelled plan ended on this month's last day
    assert inr(-1) == _d("34")  # only the archived plan (until it was archived: today) and the live plan remain
    assert inr(0) == _d("34")
    assert _d(_totals(client, auth_headers, "INR")["monthly"]) == _d("4")  # today's contracted figure is the live plan alone
    # The trial never appears.
    assert all(_d(v or 0) < 9000 for v in trend.values())


@pytest.mark.integration
def test_usage_and_one_time_purchases_appear_in_the_month_they_belong_to(
    client: TestClient, auth_headers: dict, vendor_a: Vendor, db: Session
):
    today = date.today()
    api_plan = _usage_plan(db, _tool(db, vendor_a, "OpenAI API"))
    _put(client, auth_headers, api_plan.id, today, "120")
    _put(client, auth_headers, api_plan.id, _shift(today, -1), "80")
    credits = _tool(db, vendor_a, "Credits")
    _plan(db, credits, plan_name="Top-up", billing_cycle="ONE_TIME", period_cost=Decimal("5000"), start_date=today, renewal_date=None)

    points = client.get("/api/ai-spend/trend", headers=auth_headers).json()
    assert len(points) == 12
    assert _d(points[-1]["usage_by_currency"]["USD"]) == _d("120")
    assert _d(points[-2]["usage_by_currency"]["USD"]) == _d("80")
    assert points[-3]["usage_by_currency"] == {}
    assert _d(points[-1]["one_time_by_currency"]["INR"]) == _d("5000")
    assert points[-2]["one_time_by_currency"] == {}
    assert points[-1]["monthly_by_currency"] == {}  # neither is a contracted monthly cost


@pytest.mark.integration
def test_alerts_flag_renewals_new_tools_unused_seats_budgets_and_missing_usage(
    client: TestClient, auth_headers: dict, vendor_a: Vendor, db: Session, five_ai_tools  # noqa: F811
):
    api_plan = _usage_plan(db, _tool(db, vendor_a, "OpenAI API"), budget_amount=Decimal("100"))
    assert _put(client, auth_headers, api_plan.id, date.today(), "150").status_code == 200

    alerts = client.get("/api/ai-spend/alerts", headers=auth_headers).json()
    kinds = {a["kind"] for a in alerts}
    assert kinds == {"RENEWAL", "NEW_TOOL", "UNUSED_SEATS", "BUDGET_EXCEEDED", "USAGE_MISSING"}
    assert [a["severity"] for a in alerts][0] == "critical"  # worst first
    assert [a["severity"] for a in alerts] == sorted((a["severity"] for a in alerts), key={"critical": 0, "warning": 1, "info": 2}.get)

    renewal = next(a for a in alerts if a["kind"] == "RENEWAL")
    assert renewal["product_name"] == "ChatGPT" and "10 day" in renewal["message"]
    unused = [a for a in alerts if a["kind"] == "UNUSED_SEATS"]
    assert {a["product_name"] for a in unused} == {"Copilot"}  # ChatGPT has 4 of 10 unused, under the half that is flagged
    assert _d(unused[0]["amount"]) == _d("3000")
    missing = next(a for a in alerts if a["kind"] == "USAGE_MISSING")
    assert missing["product_name"] == "OpenAI API" and _key(_shift(date.today(), -1)) in missing["message"]

    # Entering last month's usage clears that one; archiving the tool clears the rest of its alerts.
    assert _put(client, auth_headers, api_plan.id, _shift(date.today(), -1), "10").status_code == 200
    after = client.get("/api/ai-spend/alerts", headers=auth_headers).json()
    assert "USAGE_MISSING" not in {a["kind"] for a in after}
    software_service.archive_product(db, api_plan.product_id, "Admin User")
    final = client.get("/api/ai-spend/alerts", headers=auth_headers).json()
    assert "OpenAI API" not in {a["product_name"] for a in final if a["kind"] != "BUDGET_EXCEEDED"}


@pytest.mark.integration
def test_the_new_lists_need_ai_spend_access_and_are_in_the_excel_export(
    client: TestClient, auth_headers: dict, user_with_permissions, vendor_a: Vendor, db: Session
):
    from io import BytesIO

    from openpyxl import load_workbook

    plan = _usage_plan(db, _tool(db, vendor_a, "OpenAI API"), budget_amount=Decimal("100"))
    _put(client, auth_headers, plan.id, date.today(), "150")
    user_with_permissions(email="acc@test.com", permissions=department_permissions("Accounts"))
    user_with_permissions(email="it@test.com", permissions={"software": "write"})
    accounts, it = _login_headers(client, "acc@test.com", "UserPass123!"), _login_headers(client, "it@test.com", "UserPass123!")
    for path in ("/api/ai-spend/usage", "/api/ai-spend/one-time", "/api/ai-spend/not-counted", "/api/ai-spend/alerts"):
        assert client.get(path, headers=accounts).status_code == 200, path
        assert client.get(path, headers=it).status_code == 403, path

    book = load_workbook(BytesIO(client.get("/api/ai-spend/export", headers=auth_headers).content))
    assert {"Usage and API", "One-time charges", "Not counted yet", "Alerts"} <= set(book.sheetnames)
    usage_rows = [[c.value for c in row] for row in book["Usage and API"].iter_rows(min_row=2)]
    assert usage_rows and usage_rows[0][0] == "OpenAI API" and usage_rows[0][5] == 150 and usage_rows[0][9] == "Yes"
    labels = {row[0].value: row[1].value for row in book["Summary"].iter_rows(min_row=2)}
    assert labels["Actual usage this month (USD)"] == 150
    assert labels["Combined total this month: contracted + usage + one-time (USD)"] == 150
    assert not [name for name in labels if str(name).startswith("Actual this month")]
