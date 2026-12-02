# AMS Backend Analysis — Windows Desktop Agent Integration Readiness

**Date:** 2026-11-30  
**Scope:** Read-only inspection of the existing Asset Management System (AMS) backend.  
**Method:** Source models, routers, schemas, security, and startup code under `backend/`.  
**Rule:** This document separates **existing** behaviour (observed in code) from **proposed** agent APIs (not implemented). No secrets, passwords, JWT keys, or connection strings are included.

---

## 1. Backend architecture

### 1.1 Framework and language

| Item | Value | Source |
|---|---|---|
| Language | Python ≥ 3.11 | `backend/pyproject.toml` |
| Web framework | FastAPI `0.133.0` (Starlette `1.3.1`) | `backend/pyproject.toml` |
| ASGI server | Uvicorn `0.34.0` | `backend/pyproject.toml`, `start.js` |
| ORM | SQLAlchemy `2.0.36` | `backend/pyproject.toml` |
| Migrations | Alembic `1.14.0` | `backend/pyproject.toml` |
| Validation | Pydantic `2.10.3` / pydantic-settings `2.6.1` | `backend/pyproject.toml` |
| Auth crypto | PyJWT `2.15.1`, bcrypt `4.2.1` | `backend/pyproject.toml` |
| DB driver | `psycopg2-binary` (PostgreSQL only; SQLite explicitly refused) | `backend/app/core/database.py` |

Application title in FastAPI: **"Asset Tracking System"** (`backend/app/main.py`).

### 1.2 Entry point and server startup

| Concern | Detail | Source |
|---|---|---|
| ASGI app object | `app.main:app` | `backend/app/main.py`, `start.js` |
| Local launcher | `node start.js` from repo root | `start.js` |
| Local API host/port (defaults) | Host from launcher; port **8001** when not production (`API_PORT` / production **8000**) | `start.js` |
| Uvicorn invocation | `python -m uvicorn app.main:app --host … --port …` with cwd `backend/` | `start.js` |
| Interactive OpenAPI | `/docs`, `/redoc`, `/openapi.json` enabled only when `APP_ENV` is not `production` | `backend/app/main.py` |
| Health probe | `GET /api/health` (DB `SELECT 1`) | `backend/app/main.py` |

**Lifespan (`backend/app/main.py`):**

1. If automatic maintenance is disallowed for the configured DB host/name/env (`allows_automatic_maintenance`), startup skips schema patches, seed, and scheduled jobs, then yields.
2. In production, waits until Alembic revision matches this release (`wait_for_production_revision`).
3. Otherwise applies pending SQL patches (`apply_pending_schema`), runs seed (`run_seed`), syncs asset health and open-assignment locations.
4. Starts background tasks: daily health sync and email jobs.
5. Optionally mounts the built SPA when `FRONTEND_DIST` is set (`mount_frontend`).

Startup does **not** run Alembic itself; production expects the DB already at the release head.

### 1.3 API route structure

Routers are included in `backend/app/main.py`:

| Router module | Prefix | Tags |
|---|---|---|
| `backend/app/routers/auth.py` | `/api/auth` | auth |
| `backend/app/routers/users.py` | `/api/users` | users |
| `backend/app/routers/employees.py` | `/api/employees` | employees |
| `backend/app/routers/vendors.py` | `/api/vendors` | vendors |
| `backend/app/routers/assets.py` | `/api/assets` | assets |
| `backend/app/routers/lifecycle.py` | `/api` | lifecycle (assignments, returns, repairs, dump/lost/found) |
| `backend/app/routers/dashboard.py` | `/api/dashboard` | dashboard |
| `backend/app/routers/reports.py` | `/api/reports` | reports |
| `backend/app/routers/software.py` | `/api/software` | software |
| `backend/app/routers/audit.py` | `/api` | audit |
| `backend/app/routers/ai_spend.py` | `/api/ai-spend` | ai-spend |
| `backend/app/routers/inspections.py` | `/api` | inspections |
| `backend/app/routers/email.py` | `/api` | email |
| `backend/app/routers/approvals.py` | `/api` | approvals |
| `backend/app/routers/tickets.py` | `/api` | tickets |
| `backend/app/routers/invoices.py` | `/api/invoice-imports` | invoices |

There is **no** agent / device / heartbeat router.

### 1.4 Middleware and authentication architecture

**Middleware registration order** in `backend/app/main.py` (Starlette: last added runs first on the request):

1. `CORSMiddleware` — origins from `Settings.cors_origins`; credentials allowed; methods/headers `*`.
2. `ActorMiddleware` (`backend/app/core/actor.py`) — best-effort decode of Bearer JWT to store actor email in a context var for audit/history; **does not authorize**.
3. `SecurityHeadersMiddleware` (`backend/app/web.py`) — `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`; CSP on HTML responses.

**Request auth pattern:**

- Routes declare `Depends(get_current_user)` or factories from `backend/app/core/deps.py` (`require_admin`, `require_read`, `require_write`, `require_read_or_write`, `require_any_write`).
- Bearer tokens via `OAuth2PasswordBearer(tokenUrl="/api/auth/login")`.
- Module RBAC in `backend/app/core/access.py` (`can_read` / `can_write` / `is_admin`). Admins bypass module checks.

**Exception handling:** SQLAlchemy `OperationalError` → HTTP 503 JSON (`backend/app/main.py`).

---

## 2. Existing API endpoints

Authorization module names cited below are the string arguments to `require_read` / `require_write` / `require_read_or_write` in the routers. Admins satisfy all of them.

### 2.1 Asset-related — `backend/app/routers/assets.py`

Schemas: `backend/app/schemas/asset.py`.

| Method | Path | Handler | Auth | Request | Response |
|---|---|---|---|---|---|
| GET | `/api/assets/types` | `list_asset_types` | `require_read("assets")` | — | `list[AssetTypeOut]` (`id`, `code`, `name`, `useful_life_years`, `track_lifecycle`, `asset_count`) |
| DELETE | `/api/assets/types/{type_id}` | `remove_asset_type` | `require_write("assets")` | path `type_id` | 204 |
| PATCH | `/api/assets/types/{type_id}` | `update_asset_type` | `require_write("assets")` | `AssetTypeUpdate` | `AssetTypeOut` |
| GET | `/api/assets` | `list_assets` | `require_read_or_write("assets", "assignments", "returns", "repairs")` | query: `q`, `status`, `asset_type_id`, `vendor_id`, `employee_id`, `department`, `location`, `brand`, `purchase_date_from`, `purchase_date_to`, `health`, `no_serial` | `list[AssetListItem]` |
| POST | `/api/assets` | `create_asset` | `require_write("assets")` | `AssetCreate` (see §5) | `AssetDetail` 201 |
| GET | `/api/assets/{asset_id}/health` | `read_asset_health` | `require_read("assets")` | path | `AssetHealthOut` |
| GET | `/api/assets/{asset_id}` | `get_asset` | `require_read("assets")` | path | `AssetDetail` |
| POST | `/api/assets/{asset_id}/attachments` | `upload_asset_attachment` | `require_write("assets")` | form `kind`, `file` | `AttachmentOut` 201 |
| GET | `/api/assets/{asset_id}/attachments/{attachment_id}` | `download_asset_attachment` | `require_read("assets")` | path | raw file |
| DELETE | `/api/assets/{asset_id}/attachments/{attachment_id}` | `remove_asset_attachment` | `require_write("assets")` | path | 204 |
| PUT | `/api/assets/{asset_id}` | `update_asset` | `require_write("assets")` | `AssetUpdate` | `AssetDetail` |
| DELETE | `/api/assets/{asset_id}` | `delete_asset` | `require_write("assets")` | query `reason` (required) | 204 |

**`AssetListItem` fields:** `id`, `asset_code`, `asset_type_code`, `asset_type_name`, `brand`, `model`, `serial_number`, `vendor_name`, `status`, `condition`, `location`, `purchase_date`, `warranty_expiry_date`, `warranty_status`, `current_employee_name`, `current_employee_code`, `health_status`, `health_reason`, `issued_accessories`, `can_delete`.

**`AssetDetail` fields:** `id`, `asset_code`, `asset_type`, `vendor_id`, `vendor_name`, `brand`, `model`, `serial_number`, `purchase_date`, `purchase_cost`, `received_date`, `first_active_date`, `in_service_date`, `manufacturing_date`, `location`, `status`, `condition`, `notes`, `warranty_months`, `warranty_expiry_date`, `warranty_status`, `warranty_days_remaining`, `dumped_at`, `dump_reason`, `lost_at`, `lost_reason`, `repair_summary`, `specifications`, `current_assignment`, `attachments`, `source_invoice`, `history`.

Related lifecycle mutations that touch assets (same lifecycle router): `POST /api/dump`, `POST /api/lost`, `POST /api/found` — all `require_write("assets")`.

### 2.2 Employee-related — `backend/app/routers/employees.py`

Schemas: `backend/app/schemas/employee.py`.

| Method | Path | Handler | Auth | Request | Response |
|---|---|---|---|---|---|
| GET | `/api/employees` | `list_employees` | `require_read_or_write("employees", "assignments")` | query `q`, `status`, `department` | `list[EmployeeListOut]` |
| POST | `/api/employees` | `create_employee` | `require_write("employees")` | `EmployeeCreate`: `employee_code`, `name`, `email`, `department`, `designation`, `location`, `joining_date`, `status` | `EmployeeOut` 201 |
| GET | `/api/employees/{employee_id}` | `get_employee` | `require_read("employees")` | path | `EmployeeDetail` (+ `assigned_assets[]`) |
| PUT | `/api/employees/{employee_id}` | `update_employee` | `require_write("employees")` | `EmployeeUpdate` (partial) | `EmployeeOut` |
| DELETE | `/api/employees/{employee_id}` | `delete_employee` | `require_write("employees")` | path | 204 |

**`EmployeeOut` fields:** `id`, `employee_code`, `name`, `email`, `department`, `designation`, `location`, `joining_date`, `status`, `created_at`.  
**`EmployeeListOut`:** same plus `has_assigned_assets`.

### 2.3 Assignment-related — `backend/app/routers/lifecycle.py`

Schemas: `backend/app/schemas/asset.py`. Service: `backend/app/services/lifecycle.py`.

| Method | Path | Handler | Auth | Request | Response |
|---|---|---|---|---|---|
| GET | `/api/assignments` | `list_assignments` | `require_read("assignments")` | query `current_only` (bool, default false) | `list[AssignmentOut]` |
| POST | `/api/assignments` | `assign` | `require_write("assignments")` | `AssignRequest` | `AssignmentOut` 201 |
| POST | `/api/reassign` | `reassign` | `require_write("assignments")` | `ReassignRequest` | `AssignmentOut` 201 |
| PATCH | `/api/assignments/{assignment_id}/members` | `update_members` | `require_write("assignments")` | `UpdateMembersRequest` (`member_ids`) | `AssignmentOut` |
| GET | `/api/returns` | `list_returns` | `require_read("returns")` | — | `list[ReturnOut]` |
| POST | `/api/returns` | `return_asset` | `require_write("returns")` | `ReturnRequest` | `ReturnOut` 201 |

**`AssignRequest` fields:** `inspection_id`, `asset_id`, `kind` (`"employee"` \| `"team"`), `employee_id`, `team_department`, `member_ids`, `assigned_date`, `condition`, `remarks`, `accessories`.

**`AssignmentOut` fields:** `id`, `assignment_code`, `asset_id`, `asset_code`, `asset_type_name`, `brand`, `model`, `assignment_kind`, `team_department`, `employee_id`, `employee_code`, `employee_name`, `members`, `assigned_date`, `returned_date`, `assigned_by`, `condition`, `remarks`, `accessories`, `is_current`.

### 2.4 Authentication — `backend/app/routers/auth.py`

Schemas: `backend/app/schemas/auth.py`.

| Method | Path | Handler | Auth | Request | Response |
|---|---|---|---|---|---|
| POST | `/api/auth/login` | `login` | public (rate-limited) | OAuth2 form: `username`, `password` | `Token` (`access_token`, `token_type`) |
| GET | `/api/auth/me` | `me` | `get_current_user` | — | `UserOut` |
| POST | `/api/auth/session/touch` | `touch_session` | `get_current_user` | — | 204 |
| POST | `/api/auth/logout` | `logout` | `get_current_user` | — | 204 (revokes sessions) |
| POST | `/api/auth/change-password` | `change_password` | `get_current_user` | `PasswordChange` | `PasswordChangedOut` |
| POST | `/api/auth/forgot-password/send-otp` | `forgot_password_send_otp` | public | `ForgotPasswordEmail` | `MessageOut` |
| POST | `/api/auth/forgot-password/verify-otp` | `forgot_password_verify_otp` | public | `ForgotPasswordOtp` | `ResetTokenOut` |
| POST | `/api/auth/forgot-password/reset` | `forgot_password_reset` | public | `PasswordReset` | `MessageOut` |

**`UserOut` fields:** `id`, `email`, `full_name`, `role`, `is_active`, `department`, `designation`, `permissions`.

Also: `GET /api/health` in `backend/app/main.py` — unauthenticated process/DB liveness (not an agent heartbeat).

---

## 3. Database structure

### 3.1 Database type and connection configuration

| Item | Fact | Source |
|---|---|---|
| Engine | **PostgreSQL** via SQLAlchemy URL `postgresql+psycopg2://…` | `backend/app/core/config.py` (`Settings.database_url`), `backend/app/core/database.py` |
| Config source | Environment / `backend/.env` through `Settings` fields `db_host`, `db_port`, `db_name`, `db_user`, `db_password` | `backend/app/core/config.py` |
| Pool | `pool_pre_ping=True`, `pool_recycle=1800`, `connect_timeout=5` | `backend/app/core/database.py` |
| SQLite | Explicitly rejected at startup | `backend/app/core/database.py` |
| Canonical DDL | Also mirrored in `backend/schema.sql` for greenfield installs | `backend/schema.sql` |

Credentials and full connection strings are **not** documented here.

### 3.2 Asset models — `backend/app/models/asset.py`

#### `AssetType` → table `asset_types`

| Column | Type notes | Constraints |
|---|---|---|
| `id` | Integer PK | |
| `code` | String(20) | unique, indexed |
| `name` | String(100) | unique |
| `useful_life_years` | Numeric(5,2) nullable | check > 0 if set |
| `track_lifecycle` | Boolean | default true |
| `is_active` | Boolean | |
| `created_at` | timestamptz | server default now |

#### `Asset` → table `assets`

| Column | Type notes | Constraints / notes |
|---|---|---|
| `id` | Integer PK | |
| `asset_code` | String(50) | **unique**, indexed; server-generated (`AST-{TYPE}-#####`) |
| `asset_type_id` | FK → `asset_types.id` | required |
| `vendor_id` | FK → `vendors.id` | nullable |
| `brand` | String(100) | required |
| `model` | String(100) | required |
| `serial_number` | String(100) nullable | **unique**, indexed; may be empty only for stock-count imports until filled |
| `purchase_date` | Date nullable | |
| `purchase_cost` | Numeric(12,2) nullable | |
| `received_date` | Date nullable | |
| `first_active_date` | Date nullable | |
| `in_service_date` | Date nullable | |
| `manufacturing_date` | Date nullable | |
| `location` | String(100) nullable | office / site style string, **not** GPS |
| `status` | String(50) | default `AVAILABLE`, indexed |
| `condition` | String(50) | default `New` |
| `notes` | Text nullable | |
| `warranty_months` | Integer nullable | |
| `warranty_expiry_date` | Date nullable | |
| `dumped_at` / `dump_reason` | Date / Text | |
| `lost_at` / `lost_reason` | Date / Text | |
| `health_status` | String(20) nullable | last recorded health band |
| `created_at` / `updated_at` | timestamptz | |

**Hostname:** **no column** named `hostname` (or equivalent) exists on `Asset`, related models, or `backend/schema.sql` (grep across `backend/**/*.py` and SQL found none).

Related: `AssetSpecification` (`asset_specifications`, 1:1), `AssetAttachment`, `AssetHistory`, `AssetRepair`, `AssetReturn`.

### 3.3 Employee model — `backend/app/models/employee.py`

`Employee` → table `employees`

| Column | Notes |
|---|---|
| `id` | Integer PK |
| `employee_code` | String(50), unique, indexed |
| `name` | String(255) |
| `email` | String(255), unique, indexed |
| `department` | String(100) |
| `designation` | String(100) |
| `location` | String(100) — workplace location string |
| `joining_date` | Date nullable |
| `status` | String(50), default `Active` |
| `created_at` / `updated_at` | timestamptz |

Model docstring (code): employees **never sign in**; login accounts live only in `users` with **no FK** between the tables.

### 3.4 Assignment models — `backend/app/models/asset.py`

#### `AssetAssignment` → `asset_assignments`

| Column | Notes |
|---|---|
| `id` | Integer PK |
| `assignment_code` | String(50), unique (`ASN-#####`) |
| `asset_id` | FK → `assets.id`, indexed |
| `assignment_kind` | String(20), default `employee` |
| `employee_id` | FK → `employees.id`, nullable (team assignments) |
| `team_department` | String(100) nullable |
| `assigned_date` | Date |
| `returned_date` | Date nullable (**null = open**) |
| `assigned_by` | String(255) nullable |
| `condition` | String(50) nullable |
| `remarks` | Text nullable |
| `accessories` | JSONB nullable |
| `created_at` | timestamptz |

**Partial unique index** `uq_asset_assignments_one_active`: at most one open assignment per `asset_id` where `returned_date IS NULL`.

#### `AssignmentMember` → `assignment_members`

- PK `id`; FK `assignment_id` → `asset_assignments.id`; FK `employee_id` → `employees.id`
- Unique (`assignment_id`, `employee_id`)

### 3.5 Primary keys and foreign-key relationships (core inventory)

```
asset_types 1──* assets
vendors     1──* assets
assets      1──1 asset_specifications
assets      1──* asset_assignments ──? employees
assets      1──* asset_returns / asset_repairs / asset_history / asset_attachments
asset_assignments 1──* assignment_members ──* employees
users       (no FK to employees)
user_sessions ── users   (session table used by JWT sid; see §4)
```

### 3.6 Device identity fields — existing inventory

| Concept | Present? | Where |
|---|---|---|
| Asset code | **Yes** | `Asset.asset_code` (unique, system-generated) |
| Serial number | **Yes** | `Asset.serial_number` (unique when set) |
| Location (site/office) | **Yes** | `Asset.location`, `Employee.location` (strings) |
| Hostname | **No** | — |
| Device / agent id | **No** | — |
| Machine GUID / hardware UUID | **No** | — |
| Heartbeat / last_seen | **No** | — |

---

## 4. Authentication and security

### 4.1 How user login works (existing)

1. Client posts form fields to `POST /api/auth/login` (`username` = email, `password`).
2. Password verified with bcrypt (`backend/app/core/security.py`).
3. On success, `issue_user_token` (`backend/app/services/sessions.py`) inserts a `user_sessions` row and returns a JWT from `create_access_token`.
4. Client sends `Authorization: Bearer <access_token>` on subsequent calls.
5. `get_current_user` validates JWT + session row (`backend/app/core/deps.py`).

Login accounts are `User` rows (`backend/app/models/user.py`): email, hashed password, role (`Admin` / `User`), JSONB `permissions`, `token_version`, etc.

### 4.2 JWT generation and validation (existing)

| Topic | Implementation | Source |
|---|---|---|
| Algorithm | HS256 only (`ALLOWED_ALGORITHM`; `Settings.algorithm` must match) | `backend/app/core/security.py` |
| Signing key | `Settings.secret_key` (resolved; placeholders replaced with generated file-backed key) | `backend/app/core/config.py` |
| Access claims | Always `sub`, `exp`; session tokens also `role`, `tv`, `sid` | `create_access_token`, `issue_user_token` |
| Absolute expiry | `Settings.access_token_expire_minutes` (default **480** = 8 hours) | `config.py`, `security.py` |
| Idle expiry | `Settings.idle_timeout_minutes` (default **120**) enforced in `authorize_session` | `sessions.py` |
| Decode | `jwt.decode` requiring `exp` and `sub`; rejects malformed tokens | `decode_access_token` |
| Reset tokens | Separate JWTs with `purpose=password_reset`; rejected by `get_current_user` | `security.py`, `deps.py` |
| Revocation | Bump `User.token_version` + delete `user_sessions` | `revoke_user_tokens` |

Header `x-session-activity: background` disables sliding idle updates (used by silent UI refresh).

### 4.3 Protected route implementation (existing)

- Missing/invalid Bearer → 401 from `get_current_user`.
- Insufficient module permission → 403 (`FORBIDDEN_READ` / `FORBIDDEN_WRITE` / `FORBIDDEN_ADMIN`).
- `ActorMiddleware` never substitutes for `Depends(...)`.

### 4.4 Can separate device authentication be introduced safely?

**Existing:** All protected inventory APIs assume a **human user session** (email `sub`, `sid` in `user_sessions`, idle + absolute expiry, RBAC modules designed for the web UI).

**Assessment (existing constraints vs proposed):**

| Approach | Fit with current code | Risk if misused |
|---|---|---|
| Reuse human Admin/User JWT in the agent | Technically works against existing endpoints | High: long-lived agent holding a person credential; idle timeout fights always-on agents; over-privileged writes |
| New device credential model + agent routes | Not present today; can be added alongside without changing user JWT path | Preferred: isolate trust boundary |
| HMAC/shared-secret pattern (similar spirit to TasQBerry integration settings) | Integration settings exist for TasQBerry, not for Windows agents | Could inform a new agent auth design |

**Conclusion:** Separate device authentication **can** be introduced safely **if** it is a new auth path and agent APIs, not by sharing interactive user sessions. That work is **proposed**, not existing.

---

## 5. Asset registration workflow (existing)

### 5.1 How an asset is created

**Entry:** `POST /api/assets` → `create_asset` in `backend/app/routers/assets.py`  
**Auth:** `require_write("assets")`  
**Body (`AssetCreate`):** `asset_type_id`, optional `custom_asset_type_name`, `vendor_id`, `brand`, `model`, **`serial_number` (required min length 1 on this API)**, dates/cost/location/condition/notes/warranty, optional `specifications`.

**Server behaviour (observed):**

1. Resolve/validate asset type (may create type from custom name).
2. Reject duplicate `serial_number`.
3. Validate purchasable vendor when provided.
4. Allocate `asset_code` via `next_asset_code` → `AST-{type.code}-#####` (`backend/app/services/codes.py`).
5. Insert `Asset` with `status="AVAILABLE"`, canonicalize location, apply warranty.
6. Optional `AssetSpecification` row.
7. Append history action `PURCHASED`.
8. Commit; return `AssetDetail`.

Other create paths (not agent APIs): invoice import and stock-count import services can insert assets (stock import may leave serial null until later).

### 5.2 How an asset is assigned to an employee

**Entry:** `POST /api/assignments` → `assign` → `assign_asset` in `backend/app/services/lifecycle.py`  
**Auth:** `require_write("assignments")`

**Guards (existing):**

- Asset not `DUMPED`; must be `AVAILABLE`.
- No open assignment; not under repair.
- Assigned date not before previous return.
- Optional/required condition inspection for stage `ISSUE` via `inspection_id`.

**Effects:** Creates `AssetAssignment` (+ members for team), sets `asset.status = "ASSIGNED"`, may update condition/location from holder, history `ASSIGNED`, commit (IntegrityError → 400 if unique open-assignment race).

Return path: `POST /api/returns` closes the open assignment and sets status back to `AVAILABLE`.

### 5.3 Linking an existing asset to a Windows device via a stable device identifier

**Existing linkage options that can already be used as *data* keys:**

| Identifier | Usable today? | How |
|---|---|---|
| `serial_number` | **Yes** (best current fit) | Unique on `assets`; list filter `q` / detail by id after lookup; create/update APIs accept it |
| `asset_code` | **Yes** | Unique system code; ticket matching already looks up by asset code / serial (`backend/app/services/tickets.py`) |
| Hostname / machine GUID / agent device id | **No column / no API** | Cannot persist or query as first-class fields today |

**Existing limitation:** There is no API that “registers a device” or binds hostname→asset. An agent could only approximate binding by matching **serial** (or asset code) through **human-user** asset APIs — which is not a device enrollment workflow.

---

## 6. Windows Agent integration readiness

### 6.1 Existing APIs that can be reused (with caveats)

These are **existing** human/RBAC APIs. They are reusable as **building blocks** for inventory sync **only if** called with appropriate **user** credentials and module permissions — not as a finished agent contract.

| Need | Existing API | Caveat |
|---|---|---|
| Discover asset by serial / code | `GET /api/assets?q=…`, `GET /api/assets/{id}` | Requires `assets` read (or assignment/return/repair write for list) |
| Create inventory record | `POST /api/assets` | Requires assets write; requires serial; generates asset code; purchase-oriented fields |
| Update inventory fields | `PUT /api/assets/{id}` | Assets write; may require `change_reason` for sensitive edits |
| Read assignee | asset detail `current_assignment` / `GET /api/assignments` | Assignments read |
| Assign / return | `POST /api/assignments`, `POST /api/returns` | Assignments/returns write; inspection rules may block |
| List employees | `GET /api/employees` | Employees read or assignments write |
| Auth for interactive admin tooling | `/api/auth/*` | Session/idle model is for people, not daemons |
| Process health | `GET /api/health` | Not device heartbeat |

### 6.2 APIs that are missing (existing gap)

No implementations found for:

- Device enrollment / registration
- Provisioning codes
- Agent authentication (device tokens, mTLS, agent API keys)
- Heartbeat / last_seen
- Device inventory push (hostname, OS build, disk, NIC MAC, etc.)
- Configuration pull for agents
- Geolocation / network location telemetry endpoints
- Mapping table from stable device id → `assets.id`

### 6.3 Required database changes (proposed — not present)

To support a Windows agent properly, **new** persistence would be needed, for example:

| Proposed object | Purpose |
|---|---|
| `agent_devices` (or similar) | Stable device id, hostname, OS info, last_seen, enrollment state, credential hash/public key |
| Optional FK `asset_id` → `assets.id` | Link enrolled device to inventory asset |
| Optional unique external id | e.g. Windows machine GUID, in addition to serial |
| Agent config / policy tables | If configuration endpoint is required |
| Provisioning codes table | One-time enrollment secrets with expiry and scope |

**Do not overload** `Asset.location` or `Asset.notes` for hostname/telemetry long-term; those fields are inventory site/condition narratives today.

### 6.4 Recommended new agent API endpoints (proposed)

These are **recommendations only**; they do not exist in the codebase.

Suggested prefix: `/api/agent/v1` with **device auth distinct from** `get_current_user`.

| Method | Proposed path | Purpose |
|---|---|---|
| POST | `/api/agent/v1/enroll` | Exchange provisioning code + device identity → device credentials |
| POST | `/api/agent/v1/heartbeat` | Liveness + basic counters; updates `last_seen` |
| PUT | `/api/agent/v1/device` | Report hostname, OS, serial, hardware ids |
| GET | `/api/agent/v1/config` | Pull agent policy / AMS base settings |
| POST | `/api/agent/v1/link-asset` | Bind device to existing `asset_id` / serial / asset_code under rules |
| GET | `/api/agent/v1/me` | Return enrollment + linked asset summary for the calling device |

Admin-facing management (list devices, revoke, force unlink) would live under authenticated **Admin/user** routes, separate from device credentials.

**Auth recommendation (proposed):** device client credentials or signed device JWT with claims like `device_id` + `purpose=agent`, validated by a new dependency (e.g. `get_current_device`), **not** `user_sessions` idle sliding designed for browsers.

---

## 7. Summary

| Question | Answer from code |
|---|---|
| Backend stack | Python FastAPI + Uvicorn + SQLAlchemy + PostgreSQL |
| Agent APIs today | **None** |
| Best existing hardware identity field | `assets.serial_number` (unique); plus `assets.asset_code` |
| Hostname field | **Absent** |
| Human auth | OAuth2 password login → HS256 JWT + `user_sessions` (8h absolute / 2h idle defaults) |
| Safe device auth | **Possible as a new parallel mechanism**; do not reuse interactive user sessions for always-on agents |
| Integration path | Reuse asset/assignment **data model** and optionally serial matching; **add** enrollment, heartbeat, device auth, and optional device↔asset link tables/APIs |

---

## 8. Key source index

| Area | Paths |
|---|---|
| App entry / middleware | `backend/app/main.py`, `backend/app/web.py`, `backend/app/core/actor.py` |
| Launcher | `start.js` |
| Settings / DB URL construction | `backend/app/core/config.py`, `backend/app/core/database.py` |
| Auth deps / JWT | `backend/app/core/deps.py`, `backend/app/core/security.py`, `backend/app/services/sessions.py` |
| RBAC | `backend/app/core/access.py` |
| Models | `backend/app/models/asset.py`, `employee.py`, `user.py` |
| Routers | `backend/app/routers/assets.py`, `employees.py`, `lifecycle.py`, `auth.py` |
| Schemas | `backend/app/schemas/asset.py`, `employee.py`, `auth.py` |
| Codes / create helpers | `backend/app/services/codes.py`, `lifecycle.py` |
| DDL reference | `backend/schema.sql` |

---

*End of report. Existing behaviour only where cited; §6.3–6.4 are explicitly proposed.*
