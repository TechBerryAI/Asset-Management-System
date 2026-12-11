# Agent Tracking — delivery notes

**Important:** Location tracking is not considered working until a real Windows Agent has registered, obtained employee consent and Windows location permission, and uploaded a valid location to AMS. Until then the UI shows that no location is available and never invents coordinates.

For the full E2E architecture report, commands, and rollout checklist see [e2e-windows-agent-integration.md](e2e-windows-agent-integration.md).

**Location sources (2026-05 update):** AMS accepts agent wire values `satellite` / `wifi` / `cellular` (normalized to PascalCase). `ip` / `IpAddress` / `obfuscated` and approximate `Unknown` readings are rejected. Default heartbeat and location intervals are **15 minutes**.

## 1. Files created and modified

### Created
- `backend/app/models/agent.py`
- `backend/app/schemas/agent.py`
- `backend/app/services/agent_devices.py`
- `backend/app/routers/agent_device.py`
- `backend/app/routers/agent_admin.py`
- `backend/alembic/versions/a1b2c3d4e5f6_agent_device_tracking.py`
- `backend/tests/integration/test_agent_api.py`
- `frontend/src/pages/AgentTracking.tsx`
- `frontend/src/pages/AgentDeviceDetail.tsx`
- `frontend/src/components/AgentMap.tsx`
- `docs/agent-api-contract.md`
- `docs/agent-tracking-deliverables.md`

### Modified
- `backend/app/main.py` — routers + agent auth error envelope
- `backend/app/core/config.py` — agent settings
- `backend/app/models/__init__.py`
- `backend/app/services/rate_limit.py`
- `backend/app/web.py` — CSP for OSM tiles
- `backend/schema.sql` — agent tables for fresh installs
- `backend/tests/conftest.py` — truncate order
- `backend/tests/unit/test_production_revision_guard.py` — head revision
- `backend/tests/unit/test_lifecycle_migration.py` — head revision
- `backend/.env.example`
- `frontend/src/App.tsx`, `Layout.tsx`, `StatusBadge.tsx`, `types.ts`, `index.css`
- `frontend/package.json` — `leaflet`, `react-leaflet`

## 2. Database migration

- Revision: `a1b2c3d4e5f6` (revises `c7e4a9b2f1d8`)
- Additive tables only: `agent_provisioning_codes`, `agent_devices`, `agent_device_locations`, `agent_device_events`
- Does not alter existing asset/employee data

## 3. API documentation

See [agent-api-contract.md](agent-api-contract.md) for device and admin endpoints, auth, errors, retry, and consent rules.

## 4. Environment variables

Optional (defaults apply if unset). Documented in `backend/.env.example`:

| Variable | Default | Purpose |
|---|---|---|
| `AGENT_PROVISIONING_CODE_TTL_HOURS` | 48 | Code lifetime |
| `AGENT_PROVISIONING_CODE_LENGTH` | 12 | Code character length |
| `AGENT_CREDENTIAL_TTL_DAYS` | 365 | Device token expiry |
| `AGENT_CREDENTIAL_ROTATE_ON_HEARTBEAT` | false | Optional rotation |
| `AGENT_HEARTBEAT_INTERVAL_MINUTES` | 15 | Policy / config |
| `AGENT_LOCATION_INTERVAL_MINUTES` | 15 | Policy / config |
| `AGENT_LOCATION_REPORTING_ENABLED` | true | Server kill-switch |
| `AGENT_LOCATION_MODE` | periodic | Policy mode |
| `AGENT_LOCATION_RETENTION_DAYS` | 90 | History purge |
| `AGENT_LOCATION_MAX_AGE_HOURS` | 72 | Reject old points |
| `AGENT_HEARTBEAT_MAX_AGE_HOURS` | 24 | Reject old heartbeats |
| `AGENT_ONLINE_WITHIN_MINUTES` | 30 | Presence = online |
| `AGENT_STALE_AFTER_MINUTES` | 120 | Presence = stale |
| `AGENT_LOCATION_STALE_AFTER_MINUTES` | 60 | Mark location stale |

Never hardcode admin passwords or shared device secrets in source.

## 5. Run migrations

From `backend/` against the target database (after confirming `alembic current` is `c7e4a9b2f1d8` or an ancestor of this release):

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
alembic upgrade head
```

If `alembic current` shows `d4f6a8c0e2b5` (company holidays from Radheshyam), this branch includes a bridge revision so `alembic upgrade head` can apply agent tables next (`a1b2c3d4e5f6`). Do not delete production data.

## 6. Restart AMS backend

```powershell
# Development (repo root)
node start.js

# Or API only
cd backend
uvicorn app.main:app --reload --host 127.0.0.1 --port 8001
```

Production VM: restart the existing systemd / `start-vm.js` service after deploying code and running `alembic upgrade head`.

## 7. Frontend

- Nav item **Agent Tracking** (Admin only)
- List table: asset, hostname, employee, registration, version, heartbeat, location, permission, presence
- Issue provisioning code (shown once)
- Device detail: info, association, revoke/disable/deregister, map, history filters
- Leaflet + OpenStreetMap tiles; stale markers; no fabricated coordinates
- Dependencies: `leaflet`, `react-leaflet`

```powershell
cd frontend
npm install
npm run build
```

## 8. Swagger testing

With a non-production API (`docs` enabled):

1. Open `http://127.0.0.1:8001/docs`
2. Authorize with Admin JWT from `POST /api/auth/login`
3. `POST /api/agent/provisioning-codes` with an `asset_id`
4. Copy the one-time `code`
5. `POST /api/agent/v1/enroll` with that code + device payload (no Bearer)
6. Authorize device calls with `Bearer <credential.token>`
7. `POST /api/agent/v1/heartbeat` then `POST /api/agent/v1/location`
8. Inspect `GET /api/agent/devices` and location history

## 9. Windows Agent integration

Point the existing agent at AMS (Development allows HTTP):

```powershell
$env:AMS_AGENT_Environment = "Development"
$env:AMS_AGENT_ApiBaseUrl  = "http://127.0.0.1:8001/"
$env:AMS_AGENT_Endpoints__Registration      = "api/agent/v1/enroll"
$env:AMS_AGENT_Endpoints__Heartbeat         = "api/agent/v1/heartbeat"
$env:AMS_AGENT_Endpoints__DeviceInformation = "api/agent/v1/device"
$env:AMS_AGENT_Endpoints__Location          = "api/agent/v1/location"
$env:AMS_AGENT_Endpoints__Configuration     = "api/agent/v1/config"
dotnet run --project src/AMS.WindowsAgent.App
```

Full contract: [agent-api-contract.md](agent-api-contract.md). Compatible with the payload shapes in the Windows Agent `ApiContracts.cs`.

## 10. End-to-end test (one laptop)

1. Admin: open **Agent Tracking** → Issue provisioning code for the laptop’s asset → copy code.
2. On the laptop: install/run AMS Windows Agent; set base URL + endpoints above.
3. Register Device with the code; confirm Registration = Active.
4. Confirm heartbeat updates in AMS (Last heartbeat / Online).
5. In the agent: accept privacy notice and grant Windows location permission.
6. Confirm a location appears on the device detail map only after a real upload.
7. Deny/revoke permission in the agent; confirm further location posts are rejected and current coords clear while heartbeat continues.
8. Admin: revoke device credential; confirm agent shows revoked and heartbeat returns `credential_revoked`.
