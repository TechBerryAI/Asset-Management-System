"""
Pytest configuration and shared fixtures.

Uses a dedicated PostgreSQL database (asset_tracking_test by default) so
production data in asset_tracking is never touched.
"""

from __future__ import annotations

from collections.abc import Generator
from contextlib import asynccontextmanager
from urllib.parse import quote_plus

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.core.database import Base, get_db
from app.core.database_safety import enforce_test_database

# Register models on Base.metadata before importing the FastAPI app object.
import app.models  # noqa: F401
from app.main import app as fastapi_app

settings = get_settings()

TEST_DB_NAME = "asset_tracking_test"


def _test_database_url() -> str:
    """Build URL for the isolated test database (never the production DB_NAME)."""
    enforce_test_database(settings.db_host, settings.db_name)
    assert settings.db_name != TEST_DB_NAME, (
        "DB_NAME must not equal the test database name"
    )
    user = quote_plus(settings.db_user)
    password = quote_plus(settings.db_password)
    return (
        f"postgresql+psycopg2://{user}:{password}"
        f"@{settings.db_host}:{settings.db_port}/{TEST_DB_NAME}"
    )


TEST_DATABASE_URL = _test_database_url()

engine = create_engine(TEST_DATABASE_URL, pool_pre_ping=True)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

TABLES_IN_TRUNCATE_ORDER = (
    "audit_log",
    "invoice_import_items",
    "invoice_imports",
    "integration_events",
    "asset_ticket_comments",
    "asset_tickets",
    "approval_quotations",
    "company_holidays",
    "approval_steps",
    "approval_requests",
    "approval_rules",
    "email_outbox",
    "email_templates",
    "app_settings",
    "files",
    "asset_inspections",
    "software_attachments",
    "software_history",
    "software_cost_changes",
    "software_renewal_terms",
    "software_allocations",
    "software_usage_entries",
    "software_subscriptions",
    "software_products",
    "agent_device_locations",
    "agent_device_events",
    "agent_devices",
    "agent_provisioning_codes",
    "audit_events",
    "password_reset_otps",
    "asset_history",
    "asset_repairs",
    "asset_returns",
    "assignment_members",
    "asset_assignments",
    "asset_attachments",
    "asset_specifications",
    "assets",
    "asset_types",
    "vendors",
    "employees",
    "user_sessions",
    "users",
)


@asynccontextmanager
async def _noop_lifespan(_app):
    """Skip production seed / SessionLocal on TestClient startup."""
    yield


@pytest.fixture(scope="session", autouse=True)
def _prepare_test_database() -> Generator[None, None, None]:
    """Create schema once per session; drop at the end for a clean slate."""
    # Safety: refuse to run against the configured production database name
    if TEST_DB_NAME == settings.db_name:
        raise RuntimeError("Refusing to run tests against the production database")

    _drop_reporting_views()
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    yield
    _drop_reporting_views()
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def _drop_reporting_views() -> None:
    """SQL patches can create views that DROP TABLE cannot remove on its own."""
    with engine.begin() as conn:
        conn.exec_driver_sql("DROP VIEW IF EXISTS v_asset_summary")
        conn.exec_driver_sql("DROP VIEW IF EXISTS v_current_assignments")


@pytest.fixture(autouse=True)
def _reset_attempt_limits() -> Generator[None, None, None]:
    """Sign-in and reset counters are per process; each test starts with none."""
    from app.services.password_reset import RESEND_PER_EMAIL
    from app.services.rate_limit import ALL_LIMITERS

    for limiter in (*ALL_LIMITERS, RESEND_PER_EMAIL):
        limiter.clear()
    yield


@pytest.fixture(autouse=True)
def _photo_rules(request, monkeypatch) -> None:
    """Older lifecycle tests are about other rules, so photos are optional for them.

    Tests marked photo_rules run with the real defaults (photos required for returns
    and repair dispatch), which is what production uses.
    """
    if request.node.get_closest_marker("photo_rules"):
        return
    import copy

    from app.services import inspections

    relaxed = copy.deepcopy(inspections.DEFAULT_RULES)
    for stage in relaxed["stages"].values():
        stage["required"] = False
    monkeypatch.setattr(inspections, "DEFAULT_RULES", relaxed)


@pytest.fixture(autouse=True)
def _disposal_approval(request, monkeypatch) -> None:
    """Older dump tests predate the approval workflow; tests marked approval_rules
    run with the production rule (no dump without an approved disposal request)."""
    from app.services import approvals

    settings = dict(approvals.DEFAULT_SETTINGS)
    # Older approval tests send a purchase straight for approval; tests marked quotation_flow
    # run with the production rule (vendor quotations first).
    if not request.node.get_closest_marker("quotation_flow"):
        settings["require_quotation"] = False
    if not request.node.get_closest_marker("approval_rules"):
        settings["require_disposal_approval"] = False
    monkeypatch.setattr(approvals, "DEFAULT_SETTINGS", settings)


@pytest.fixture(autouse=True)
def _mail_configured(monkeypatch) -> None:
    """Reset codes need SMTP settings; tests replace the sender, so never send real mail."""
    monkeypatch.setattr("app.services.password_reset.mail_configured", lambda: True)


@pytest.fixture
def db() -> Generator[Session, None, None]:
    """SQLAlchemy session bound to the test database (clean slate each test)."""
    with engine.begin() as conn:
        for table in TABLES_IN_TRUNCATE_ORDER:
            conn.execute(text(f"TRUNCATE TABLE {table} RESTART IDENTITY CASCADE"))

    session = TestingSessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def client(db: Session) -> Generator[TestClient, None, None]:
    """FastAPI TestClient with get_db overridden and lifespan seeding disabled."""

    def override_get_db() -> Generator[Session, None, None]:
        try:
            yield db
        finally:
            pass

    original_lifespan = fastapi_app.router.lifespan_context
    fastapi_app.router.lifespan_context = _noop_lifespan
    fastapi_app.dependency_overrides[get_db] = override_get_db

    with TestClient(fastapi_app) as test_client:
        yield test_client

    fastapi_app.dependency_overrides.clear()
    fastapi_app.router.lifespan_context = original_lifespan


@pytest.fixture
def auth_headers(client: TestClient, admin_user) -> dict[str, str]:
    """Bearer token headers for the admin test user."""
    response = client.post(
        "/api/auth/login",
        data={"username": admin_user.email, "password": "AdminPass123!"},
    )
    assert response.status_code == 200, response.text
    token = response.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


# Re-export fixture modules so pytest discovers them via conftest imports
pytest_plugins = [
    "tests.fixtures.users",
    "tests.fixtures.employees",
    "tests.fixtures.vendors",
    "tests.fixtures.assets",
    "tests.fixtures.software",
]
