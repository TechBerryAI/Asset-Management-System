import asyncio
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app.core.config import get_settings
from app.core.database import SessionLocal, engine
from app.core.database_revision import ProductionRevisionError
from app.core.database_safety import allows_automatic_maintenance
from app.core.db_startup import wait_for_production_revision
from app.routers import (
    agent_admin,
    agent_device,
    ai_spend,
    map_tiles,
    admin_access,
    approvals,
    assets,
    audit,
    auth,
    dashboard,
    email,
    employees,
    floor_map,
    inspections,
    invoices,
    lifecycle,
    reports,
    software,
    tickets,
    user_manual,
    users,
    vendors,
)
from app.schema_upgrade import apply_pending_schema
from app.seed import run_seed
from app.services.agent_devices import AgentAuthError
from app.services.asset_health import sync_asset_health
from app.services.email_jobs import run_email_jobs
from app.services.health_scheduler import run_daily_health_sync
from app.services.locations import sync_open_assignment_locations
from app.core.actor import ActorMiddleware
from app.services import audit_trail  # noqa: F401  (installs the audit trail session hooks)
from app.web import SecurityHeadersMiddleware, mount_frontend

settings = get_settings()

DB_UNAVAILABLE_DETAIL = "Database is unavailable (503). PostgreSQL is not reachable right now."


@asynccontextmanager
async def lifespan(_: FastAPI):
    # schema.sql creates a new database. Existing databases receive SQL patches
    # that do not yet have an Alembic revision. Lifecycle columns are owned by
    # revision e8c1a4f2b7d9 and are not added here. A development process pointed
    # at the company database does not apply those patches, seed data, or the
    # daily health job. Production does, only after the database is already at
    # this release's Alembic head. Startup never runs Alembic itself.
    if not allows_automatic_maintenance(settings.db_host, settings.db_name, settings.app_env):
        print(
            "[startup] Skipping schema patches, seed, demo data, and scheduled maintenance "
            f"for {settings.db_name} on {settings.db_host}. "
            "Application reads and writes still change records in this database."
        )
        yield
        return
    if settings.app_env.strip().lower() == "production":
        # The check runs in a worker thread so the wait does not freeze the event loop.
        # Schema patches and seed data run only after the revision matches.
        try:
            head = await asyncio.to_thread(
                wait_for_production_revision,
                engine,
                timeout=settings.db_startup_timeout_seconds,
                initial_delay=settings.db_startup_retry_initial_seconds,
                max_delay=settings.db_startup_retry_max_seconds,
                host=settings.db_host,
                port=settings.db_port,
            )
        except ProductionRevisionError as exc:
            print(f"[startup] {exc}")
            raise
        print(f"[startup] Database revision {head} matches this release.")
    try:
        apply_pending_schema(engine)
    except OperationalError:
        print(
            f"[startup] Cannot reach PostgreSQL at {settings.db_host}:{settings.db_port}. "
            "The API will start, but login and data calls will fail until the database is reachable."
        )
    else:
        db = SessionLocal()
        try:
            run_seed(db)
            # Silent baseline on first run, then records changes caused by time passing.
            sync_asset_health(db)
            sync_open_assignment_locations(db)
        except OperationalError:
            print(
                f"[startup] Cannot reach PostgreSQL at {settings.db_host}:{settings.db_port}. "
                "The API will start, but login and data calls will fail until the database is reachable."
            )
        finally:
            db.close()
    # Health changes caused only by time passing are recorded once a day.
    health_task = asyncio.create_task(run_daily_health_sync(SessionLocal))
    # Queued emails, retries, vendor reminders and escalations (plan item 3).
    email_task = asyncio.create_task(run_email_jobs(SessionLocal))
    try:
        yield
    finally:
        for task in (health_task, email_task):
            task.cancel()
        for task in (health_task, email_task):
            with suppress(asyncio.CancelledError):
                await task


_production = settings.app_env.strip().lower() == "production"
app = FastAPI(
    title="Asset Tracking System",
    version="1.0.0",
    lifespan=lifespan,
    docs_url=None if _production else "/docs",
    redoc_url=None if _production else "/redoc",
    openapi_url=None if _production else "/openapi.json",
)

app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(ActorMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(OperationalError)
async def database_unavailable_handler(_request: Request, _exc: OperationalError):
    return JSONResponse(status_code=503, content={"detail": DB_UNAVAILABLE_DETAIL})


@app.exception_handler(AgentAuthError)
async def agent_auth_error_handler(_request: Request, exc: AgentAuthError):
    headers = {}
    if exc.http_status in (401, 403):
        headers["WWW-Authenticate"] = "Bearer"
    return JSONResponse(
        status_code=exc.http_status,
        content={"error": {"code": exc.code, "message": exc.message}},
        headers=headers,
    )


app.include_router(auth.router)
app.include_router(users.router)
app.include_router(user_manual.router)
app.include_router(floor_map.router)
app.include_router(admin_access.router)
app.include_router(employees.router)
app.include_router(vendors.router)
app.include_router(assets.router)
app.include_router(lifecycle.router)
app.include_router(dashboard.router)
app.include_router(reports.router)
app.include_router(software.router)
app.include_router(audit.router)
app.include_router(ai_spend.router)
app.include_router(inspections.router)
app.include_router(email.router)
app.include_router(approvals.router)
app.include_router(tickets.router)
app.include_router(invoices.router)
app.include_router(agent_device.router)
app.include_router(agent_device.alias_router)
app.include_router(agent_admin.router)
app.include_router(map_tiles.router)


@app.get("/api/health")
def health():
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except OperationalError:
        return JSONResponse(status_code=503, content={"detail": DB_UNAVAILABLE_DETAIL})
    return {"status": "ok", "database": "up"}


# Production: the built frontend is served from here, after every API route, so the
# app runs on one origin without a development server. Development uses Vite instead.
if settings.frontend_dist:
    if not mount_frontend(app, settings.frontend_dist):
        print(f"[startup] FRONTEND_DIST is set but {settings.frontend_dist} has no index.html. Run the frontend build.")
