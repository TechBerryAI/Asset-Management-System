# AMS Windows Agent — End-to-End Integration Report

Generated from the live repositories on this workstation. Secrets are never shown.

## 1. Existing architecture (inspection)

| Layer | Location | Role |
|---|---|---|
| FastAPI backend | `Asset-Management-System/backend` (`app/main.py`) | Auth, assets, employees, agent enroll/heartbeat/location/admin |
| PostgreSQL | Configured host `192.168.1.160:5432`, database `asset_tracking` (from local `.env`; password not displayed) | Persistent AMS data |
| Admin dashboard | `Asset-Management-System/frontend` | Vite/React; **Agent Tracking** + device detail/map |
| Windows Agent | `AMS Windows Agent` (.NET WPF) | Enrollment, DPAPI credentials, heartbeat, consent-gated Geolocator, offline queue |

**Device API (actual routes, not speculative):**

- `POST /api/agent/v1/enroll`
- `POST /api/agent/v1/heartbeat`
- `POST /api/agent/v1/device`
- `POST /api/agent/v1/location`
- `GET /api/agent/v1/config`
- Admin: `/api/agent/provisioning-codes`, `/api/agent/devices`, associate / revoke / location-history / activity

**Schema adaptation (vs. brief entity names):** existing additive tables `agent_provisioning_codes`, `agent_devices` (credential hash + consent fields on the device row), `agent_device_locations`, `agent_device_events`. Separate `agent_credentials` / `agent_heartbeats` / `device_location_consents` tables were **not** duplicated; heartbeats update device columns + audit events; consent is carried on heartbeat `locationStatus` / `consentNoticeVersion`.

**Production topology:**

- Ubuntu API: `192.168.1.128:8001`
- Rocky PostgreSQL: `192.168.1.160:5432` (API only; agents never open Postgres)
- Agent Production URL: `https://192.168.1.128:8001/` (HTTPS after trusted cert)
- Agent Development URL: `http://127.0.0.1:8001/`

## 2. Files created (this integration track)

Primary deliverable docs and existing agent-tracking modules (already in AMS):

- `docs/agent-api-contract.md`
- `docs/agent-tracking-deliverables.md`
- `docs/e2e-windows-agent-integration.md` (this file)
- Backend: `app/models/agent.py`, `app/schemas/agent.py`, `app/services/agent_devices.py`, `app/routers/agent_device.py`, `app/routers/agent_admin.py`, Alembic `a1b2c3d4e5f6_agent_device_tracking.py`, `tests/integration/test_agent_api.py`
- Frontend: `AgentTracking.tsx`, `AgentDeviceDetail.tsx`, `AgentMap.tsx`, related types/nav

## 3. Files modified (latest phase)

**AMS backend**

- `app/schemas/agent.py` — normalize agent lower-case location sources; reject `ip` / `IpAddress` / `obfuscated`; reject approximate `Unknown`
- `app/core/config.py` — default `agent_location_interval_minutes` = 15
- `backend/.env.example` — document interval 15
- `tests/integration/test_agent_api.py` — wire-source + IP rejection cases
- `docs/agent-api-contract.md`, `docs/agent-tracking-deliverables.md`

**Windows Agent**

- `src/AMS.WindowsAgent.App/appsettings.json` — location interval 15
- `src/AMS.WindowsAgent.Core/Models/AgentSettings.cs` — default location interval 15
- Tests updated for the new default (`PolicyAndValidationTests`, `SettingsAndStartupTests`, `ViewModelTests`, `Fakes`)

(Agent-side IP source rejection via `LocationSourcePolicy` was already in place from the prior phase.)

## 4. Backend implementation summary

- One-time hashed provisioning codes bound to assets; enroll returns opaque device Bearer (bcrypt-hashed server-side).
- Heartbeat updates presence, agent version, consent/`locationStatus`; optional credential rotation (off by default).
- Location requires non-blocked consent, valid coords, allowed source (`Satellite`/`WiFi`/`Cellular` after normalization); IP-based sources rejected with `422`.
- Admin APIs require existing admin role: list/detail, associate asset, revoke/disable/deregister, paginated location history + CSV export, activity feed.
- Online/offline derived from last heartbeat vs `AGENT_ONLINE_WITHIN_MINUTES` (default 30).
- Rate limits on enroll/heartbeat/location; idempotent location/device events via `eventId`.

## 5. Windows Agent implementation summary

- IT configures API base URL + provisioning code; no silent self-registration.
- Stable client device id + DPAPI-protected credential store.
- Privacy dialog (Allow / Not Now); consent stored locally and reflected via heartbeat.
- Windows.Devices.Geolocation only; policy rejects IP / unknown / obfuscated for upload; never fabricates coordinates.
- Background scheduler: heartbeat 15 min, location 15 min (defaults); exponential backoff + SQLite offline queue.
- Structured rotating logs; secrets and precise location payloads not written to logs.
- Production forbids plain HTTP; Development allows `http://127.0.0.1:8001/`.

## 6. PostgreSQL schema / migration

- Revision `a1b2c3d4e5f6` (additive only).
- Unique `client_device_id` / `server_device_id`; FK to assets; timezone-aware timestamps; location retention purge (`AGENT_LOCATION_RETENTION_DAYS`, default 90).
- Do **not** run destructive migrations against production. Upgrade only after backup.

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
# Ensure .env points at the intended DB (company: 192.168.1.160 / asset_tracking)
alembic current
alembic upgrade head
```

## 7. Dashboard implementation summary

- Admin nav: **Agent Tracking** inventory (hostname, device id, manufacturer/model, serial, employee, asset, registration, agent version, last heartbeat, online/offline, location permission).
- Device detail: sync/consent/latest location, map (Leaflet/OSM), history, associate/revoke with confirmations.
- Location history restricted to admin APIs; unauthorized users cannot load agent routes.

## 8. API endpoint documentation

See [agent-api-contract.md](agent-api-contract.md). Device payloads are camelCase; admin payloads snake_case (existing AMS convention).

## 9. Environment configuration template (no secrets)

```env
DB_HOST=192.168.1.160
DB_PORT=5432
DB_NAME=asset_tracking
DB_USER=postgres
DB_PASSWORD=   # set via secure channel; never commit
SECRET_KEY=    # >= 32 chars in production
CORS_ORIGINS=http://192.168.1.128:5173,http://localhost:5173
AGENT_HEARTBEAT_INTERVAL_MINUTES=15
AGENT_LOCATION_INTERVAL_MINUTES=15
AGENT_LOCATION_REPORTING_ENABLED=true
AGENT_LOCATION_RETENTION_DAYS=90
AGENT_ONLINE_WITHIN_MINUTES=30
```

Agent (Development):

```powershell
$env:AMS_AGENT_Environment = "Development"
$env:AMS_AGENT_ApiBaseUrl  = "http://127.0.0.1:8001/"
```

Agent (Production): set `Environment=Production` and `ApiBaseUrl=https://192.168.1.128:8001/` with a trusted certificate. Do not fall back to localhost.

## 10. Ubuntu deployment instructions

1. Deploy AMS backend code to `192.168.1.128`.
2. Set `.env` DB host to Rocky `192.168.1.160` (API-only DB access).
3. `alembic upgrade head` on the application server.
4. Restart API (systemd / `node start-vm.js` / existing process manager) listening on port **8001**.
5. Health: `curl http://127.0.0.1:8001/api/health` (or project health route if named differently — verify with `/docs` on non-prod).
6. Install TLS termination (nginx/caddy or cert on uvicorn) before pointing production agents at `https://192.168.1.128:8001/`. Document cert trust for domain/IP as used by IT.

## 11. Rocky PostgreSQL requirements

- Listen for application server `192.168.1.128` only (do not expose 5432 to Windows clients or the internet).
- Role/database already used by AMS (`asset_tracking`); grant only what the API user needs.
- Backups before migration; no automated firewall/pg_hba changes from this repo.

## 12. Windows Agent build and installation

```powershell
cd "C:\Users\DELL\Documents\GitHub\AMS Windows Agent"
dotnet build AMS.WindowsAgent.sln -c Release
# Installer (Inno Setup):
# iscc src\AMS.WindowsAgent.Installer\AMS.WindowsAgent.iss
# or installer.iss at repo root if that is the active script
```

Installer must **not** embed a permanent shared secret. IT enters server URL + one-time provisioning code after install.

## 13. One-laptop testing procedure

1. Admin: Agent Tracking → issue provisioning code for the laptop asset.
2. Install agent; set Production HTTPS URL (or Development HTTP for lab).
3. Register with the code; confirm device appears Registered.
4. Assign/confirm asset + employee via existing AMS assignment + device associate.
5. Wait for heartbeat (~15 min or force sync); confirm Online.
6. Allow privacy + Windows location; confirm Satellite/WiFi/Cellular point on map (never IP).
7. Withdraw consent; confirm location uploads stop; heartbeat continues.
8. Disconnect LAN; confirm retries; reconnect and flush queue.
9. Revoke device; confirm authenticated calls fail with `credential_revoked`.

## 14. Automated test results (this workstation)

| Suite | Passed | Failed | Skipped |
|---|---:|---:|---:|
| AMS `tests/integration/test_agent_api.py` | 8 | 0 | 0 |
| Agent Core.Tests | 206 | 0 | 0 |
| Agent Infrastructure.Tests | 170 | 0 | 0 |
| Agent App.Tests | 118 | 0 | 0 |

Backend tests require `DB_HOST=127.0.0.1` and a disposable `DB_NAME` ≠ `asset_tracking` / ≠ the internal test DB name constraint pair (e.g. `asset_tracking_local`); pytest then uses `asset_tracking_test`. **Never** point pytest at `192.168.1.160`.

Full AMS `pytest tests/` may still be running or take longer; agent API integration coverage for this feature is the suite above.

## 15. Remaining blockers (live environment)

Live audit details: [deployment-readiness-live-e2e.md](deployment-readiness-live-e2e.md).

- **AMS service down / unreachable** on `192.168.1.128` (`5173`/`8001`/`443` closed from LAN at audit time). Restart `asset-management.service` on the VM (SSH from this workstation was denied).
- Production listener is **`http://192.168.1.128:5173`** (systemd drop-in), not a dedicated `:8001` process — align agent URLs after HTTPS proxy design.
- **TLS certificate** + reverse proxy required before Production agent mode (`start-vm.js` is plain HTTP only; agent Production rejects HTTP).
- DB migration **already at** `a1b2c3d4e5f6` on Rocky `asset_tracking` — no upgrade needed now; still backup before any future migration.
- **PostgreSQL :5432 reachable from Windows** — tighten to Ubuntu-only.
- **Physical laptop** E2E must be signed off by IT after the API is back up.

## 16. Production rollout checklist

- [ ] Backup PostgreSQL on Rocky
- [ ] Deploy backend + run `alembic upgrade head`
- [ ] Restart FastAPI on `:8001`; verify health
- [ ] Confirm Agent Tracking UI on dashboard
- [ ] Issue test provisioning code; enroll one lab laptop
- [ ] Verify heartbeat + consented location rows in DB
- [ ] Enable HTTPS + agent Production URL
- [ ] Document IT install steps (URL, code, consent)
- [ ] Revoke lab device and confirm rejection
- [ ] Roll out installer to fleet

---

## Exact commands

```powershell
# API (dev)
cd C:\Users\DELL\Documents\GitHub\Asset-Management-System\backend
.\.venv\Scripts\Activate.ps1
uvicorn app.main:app --host 127.0.0.1 --port 8001

# Health (adjust path if your build uses a different health route)
Invoke-WebRequest http://127.0.0.1:8001/docs -UseBasicParsing

# Migrations
alembic upgrade head

# Postgres connectivity from API host (password via env / .pgpass — do not echo)
# On Ubuntu: psql -h 192.168.1.160 -U postgres -d asset_tracking -c 'SELECT 1'

# Agent build
cd "C:\Users\DELL\Documents\GitHub\AMS Windows Agent"
dotnet build AMS.WindowsAgent.sln -c Release
dotnet test AMS.WindowsAgent.sln -c Release

# Backend agent tests only (safe local DB)
cd C:\Users\DELL\Documents\GitHub\Asset-Management-System\backend
$env:DB_HOST='127.0.0.1'; $env:DB_NAME='asset_tracking_local'
.\.venv\Scripts\python.exe -m pytest tests/integration/test_agent_api.py -q
```
