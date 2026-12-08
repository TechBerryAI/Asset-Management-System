"""A read-only account cannot change anything through the API: every write route is tried."""

from __future__ import annotations

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from app.main import app as fastapi_app
from tests.fixtures.users import _login_headers

WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
# Routes any signed-in person may use on their own account, and the signed webhook.
SELF_SERVICE = {
    "/api/auth/login",
    "/api/auth/logout",
    "/api/auth/change-password",
    "/api/auth/session/touch",
    "/api/auth/forgot-password/send-otp",
    "/api/auth/forgot-password/verify-otp",
    "/api/auth/forgot-password/reset",
    "/api/integrations/tasqberry/events",
    # Builds a blank bill-format PDF for the chosen asset type; it stores nothing.
    "/api/invoice-imports/requirement-form",
}
# Approvers need no module access; these check the request and refuse inside the service.
REQUEST_SCOPED = {
    "/api/approvals/{request_id}/approve",
    "/api/approvals/{request_id}/reject",
    "/api/approvals/{request_id}/send-back",
    "/api/approvals/{request_id}/cancel",
    "/api/approvals/{request_id}/resend",
    "/api/email/outbox/{email_id}/retry",
    "/api/email/outbox/{email_id}/cancel",
    "/api/email/outbox/{email_id}/replied",
}
READ_EVERYTHING = {
    module: "read"
    for module in (
        "dashboard", "employees", "vendors", "assets", "assignments", "repairs", "returns", "reports",
        "software", "audit", "ai_spend", "approvals", "tickets", "invoices",
    )
}


def _write_routes() -> list[tuple[str, str]]:
    out = []
    for route in fastapi_app.routes:
        if isinstance(route, APIRoute):
            for method in route.methods & WRITE_METHODS:
                out.append((method, route.path))
    return sorted(out)


@pytest.mark.integration
def test_read_only_account_is_refused_on_every_write_route(client: TestClient, user_with_permissions):
    user_with_permissions(email="viewer@test.com", permissions=READ_EVERYTHING)
    headers = _login_headers(client, "viewer@test.com", "UserPass123!")
    routes = _write_routes()
    assert len(routes) > 60
    allowed_through: list[str] = []
    for method, path in routes:
        if path in SELF_SERVICE:
            continue
        url = path
        for name in ("asset_id", "repair_id", "request_id", "email_id", "ticket_id", "import_id", "event_id",
                     "vendor_id", "employee_id", "user_id", "product_id", "subscription_id", "type_id",
                     "attachment_id", "assignment_id", "file_id", "code", "allocation_id"):
            url = url.replace("{" + name + "}", "1" if name != "code" else "REPAIR_REQUEST")
        response = client.request(method, url, headers=headers, json={})
        if path in REQUEST_SCOPED:
            ok = response.status_code in (400, 403, 404)
        else:
            ok = response.status_code == 403
        if not ok:
            allowed_through.append(f"{method} {path} -> {response.status_code}")
    assert allowed_through == []
