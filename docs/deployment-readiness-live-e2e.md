# AMS — Post-Implementation Deployment Readiness & Live E2E Audit

Date: 2026-05-08 (workstation audit). Secrets are never printed.

Source report: [e2e-windows-agent-integration.md](e2e-windows-agent-integration.md)

---

## PHASE 1 — Deployment readiness audit

### 1. Backend files present

| File | Status |
|---|---|
| `backend/app/models/agent.py` | Present |
| `backend/app/schemas/agent.py` | Present (source normalize + IP reject) |
| `backend/app/services/agent_devices.py` | Present |
| `backend/app/routers/agent_device.py` | Present (`/api/agent/v1/*`) |
| `backend/app/routers/agent_admin.py` | Present (`require_admin` on all routes) |
| `backend/app/main.py` includes agent routers + `/api/health` | Present |
| `backend/tests/integration/test_agent_api.py` | Present |
| Frontend `AgentTracking.tsx` / `AgentDeviceDetail.tsx` / `AgentMap.tsx` | Present |

### 2. Alembic migrations

| Item | Value |
|---|---|
| Repo head | `a1b2c3d4e5f6` |
| Migration file | `alembic/versions/a1b2c3d4e5f6_agent_device_tracking.py` (additive) |
| Parent | `d4f6a8c0e2b5` |

### 3. Agent API ↔ .NET contract

| Check | Result |
|---|---|
| Paths in `appsettings.json` | `api/agent/v1/enroll|heartbeat|device|location|config` |
| JSON naming | Agent uses `JsonSerializerDefaults.Web` (camelCase) ↔ backend `CamelModel` |
| Fields | ProvisioningCode, DeviceInfo, Heartbeat locationStatus/consentNoticeVersion, Location source/isApproximate |
| Location sources | Agent sends `satellite`/`wifi`/`cellular`; backend normalizes; rejects `ip` |
| TLS bypass | **None** — `SocketsHttpHandler` has no custom cert callback |
| Production HTTP | Rejected unless `Environment=Development` |

### 4. Dashboard ↔ backend

Admin types in `frontend/src/types.ts` (`AgentDevice`, location history, presence) match snake_case admin schemas. Admin routes all use `Depends(require_admin)`.

### 5. Intervals

| Component | Heartbeat | Location |
|---|---|---|
| Agent defaults | 15 min | 15 min |
| Backend config defaults | 15 min | 15 min |

### 6. Production URL / localhost fallback

- Agent Production: empty `ApiBaseUrl` by default; **does not** fall back to localhost.
- Invalid/non-HTTPS Production URLs are cleared/disabled.
- Lab note: this workstation currently has `AMS_AGENT_Environment=Development` set in the user environment — clear it before Production agent testing.

### 7. Secrets

- No hardcoded device/API passwords found in agent or backend app code.
- Backend `.env` holds DB/SECRET/ADMIN values locally (gitignored pattern); not echoed here.

### 8. TLS validation

- Agent: system certificate validation remains enabled (no bypass handlers).
- AMS production launcher (`start-vm.js` / `launcher/config.js`): **plain HTTP only**; retired `SSL_CERTFILE` / `SSL_KEYFILE` / `REVERSE_PROXY`.

### Phase 1 blockers

1. **Ubuntu AMS process is not listening** on `192.168.1.128` ports `8000`, `8001`, `5173`, `5174`, `80`, or `443` from this LAN workstation.
2. **SSH to Ubuntu denied** from this workstation (no key/password in BatchMode) — cannot restart or inspect systemd remotely.
3. **Port contract mismatch:** deployment docs/systemd use **WEB_PORT=5173** (combined UI+API). Agent Production target in prior docs used `https://192.168.1.128:8001/`. Align IT configuration to the **actual** listener after restart.
4. **HTTPS not implemented** in the production launcher; Production agent mode requires HTTPS. Needs reverse proxy or TLS termination change (admin action).
5. **Latest backend code** with source normalization must be confirmed deployed on the VM (schema already at head; process currently down so OpenAPI live check impossible).
6. **PostgreSQL 5432 is reachable from this Windows laptop** — contradicts the “agents/Windows never talk to Postgres” network policy; tighten `pg_hba`/firewall to Ubuntu `192.168.1.128` only (ops).

---

## PHASE 2 — Database readiness (non-destructive)

### Connectivity (from this workstation using AMS `.env` credentials)

| Check | Result |
|---|---|
| Host `192.168.1.160:5432` TCP | Open |
| Auth + `SELECT 1` on `asset_tracking` | **OK** |
| DB user | `postgres` (configured) |
| Alembic current on DB | **`a1b2c3d4e5f6`** (= repo head) |
| Agent tables | `agent_provisioning_codes`, `agent_devices`, `agent_device_locations`, `agent_device_events` |
| Existing AMS tables | `assets`, `employees`, `users`, `asset_assignments` preserved |
| FKs / indexes | Present (device→assets, locations→devices, unique client/server ids, event_id uniqueness) |

Probe script (safe, read-only):

```powershell
cd C:\Users\DELL\Documents\GitHub\Asset-Management-System\backend
$env:DB_HOST='192.168.1.160'; $env:DB_NAME='asset_tracking'; $env:PYTHONPATH='.'
.\.venv\Scripts\python.exe scripts\read_only_agent_schema_probe.py
```

### Ubuntu → PostgreSQL

Not verified from the Ubuntu host in this session (no SSH). After login on `192.168.1.128`:

```bash
# On Ubuntu — password via .env / .pgpass; do not echo
cd /home/asset/projects/Asset-Management-System/backend   # path per deploy docs
source .venv/bin/activate   # or project venv path
python - <<'PY'
from app.core.config import get_settings
from sqlalchemy import create_engine, text
s = get_settings()
print(s.db_host, s.db_name)
with create_engine(s.database_url).connect() as c:
    print(c.execute(text('SELECT 1')).scalar())
PY
```

### Migration commands (DO NOT RUN without backup + explicit authorization)

Schema is **already at head**. No migration is required unless a future revision appears.

```bash
# On Ubuntu application server, after verified backup:
cd /path/to/Asset-Management-System/backend
source .venv/bin/activate
alembic current          # expect a1b2c3d4e5f6
alembic heads            # expect a1b2c3d4e5f6
# Only if current != head AND backup confirmed:
# alembic upgrade head
```

**Not run in this audit:** `alembic upgrade`, drop/create, truncate, or any write DDL.

---

## PHASE 3 — Ubuntu backend deployment

### Live probe results (from Windows LAN)

| Endpoint | Result |
|---|---|
| `http://192.168.1.128:8001/api/health` | Connection failed |
| `https://192.168.1.128:8001/api/health` | Connection failed |
| `http://192.168.1.128:5173/api/health` | Connection failed |
| TCP 22 (SSH) | Open (auth failed without credentials) |

Conclusion: **AMS is not serving right now.** Do not start a second copy from a laptop; restart the existing systemd unit on the VM.

### Existing systemd (from repo)

- Base unit on VM: `asset-management.service` (not in git)
- Drop-in: `deploy/systemd/zz-internal-http.conf` → `WEB_HOST=192.168.1.128`, `WEB_PORT=5173`, `ExecStart=/usr/bin/node start-vm.js`
- Docs: `docs/deployment.md`, `deploy/INTERNAL_HTTP.md`

### Exact ops commands (on Ubuntu, authorized window)

```bash
# Status only
sudo systemctl status asset-management.service
sudo ss -lntp | grep -E '5173|8001|8000'

# Config check without starting a duplicate process
cd /home/asset/projects/Asset-Management-System
node start-vm.js --check-config

# Restart existing unit only (does not invent a second listener)
sudo systemctl daemon-reload
sudo systemctl restart asset-management.service
sudo systemctl status asset-management.service --no-pager

# Health (production default port 5173 per drop-in)
curl -sS http://127.0.0.1:5173/api/health
curl -sS http://192.168.1.128:5173/api/health

# Confirm agent routes exist (non-prod docs may be disabled when APP_ENV=production)
curl -sS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:5173/api/agent/devices
# Expect 401/403 without admin JWT — proves route + auth gate
```

### After service is up — verify from a Windows admin browser

1. Open `http://192.168.1.128:5173/` (until HTTPS is ready).
2. Admin login → **Agent Tracking**.
3. Issue provisioning code; enroll lab agent with matching base URL.

### Phase 3 blockers

- Service down / unreachable on LAN.
- No remote SSH from this agent session to perform the restart.
- Confirm whether IT still wants agents on **:8001** or the supported **:5173** production listener.

---

## PHASE 4 — HTTPS production readiness

Target previously stated: `https://192.168.1.128:8001/`

### Current code reality

`launcher/config.js` and `start-vm.js` intentionally serve **plain HTTP only**. Setting `SSL_CERTFILE` / `SSL_KEYFILE` is ignored and noted as retired.

The Windows Agent in Production **requires HTTPS** and **validates certificates** (no bypass). Therefore Production agent traffic cannot legally use `http://192.168.1.128:5173/` without changing agent Environment to Development (not acceptable for fleet).

### Recommended approach (administrator action)

Prefer **nginx (or Caddy) TLS termination** in front of the existing plain-HTTP uvicorn, without re-enabling retired in-process SSL flags:

1. Keep `asset-management.service` on `127.0.0.1:5173` (or keep LAN bind temporarily during cutover).
2. Install a certificate whose **SAN includes IP `192.168.1.128`** (or use a DNS name employees will type, e.g. `ams.company.local`, and put that in the cert SAN instead of the raw IP).
3. Terminate TLS on `:443` (or `:8001` if IT insists on that port) and reverse-proxy to `http://127.0.0.1:5173`.
4. Distribute the issuing CA (or the self-signed cert) to Windows laptops via GPO / IT image so .NET trusts it.
5. Configure agents: `Environment=Production`, `ApiBaseUrl=https://192.168.1.128/` (or `https://ams.company.local/`) — **no** localhost fallback.

#### Example: create an IP-SAN certificate (ops, on a secure admin machine)

```bash
# Example only — adjust paths/org; do not commit private keys
openssl req -x509 -newkey rsa:4096 -sha256 -days 825 -nodes \
  -keyout ams-192.168.1.128.key \
  -out ams-192.168.1.128.crt \
  -subj "/CN=192.168.1.128" \
  -addext "subjectAltName=IP:192.168.1.128"
```

Windows trust (lab): import `ams-192.168.1.128.crt` into **Trusted Root Certification Authorities** (Local Machine) via IT.

#### Example nginx snippet

```nginx
server {
    listen 8001 ssl;
    server_name 192.168.1.128;
    ssl_certificate     /etc/ssl/ams/ams-192.168.1.128.crt;
    ssl_certificate_key /etc/ssl/ams/ams-192.168.1.128.key;
    location / {
        proxy_pass http://127.0.0.1:5173;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-Proto https;
    }
}
```

Note: AMS uvicorn is started with `--no-proxy-headers` today; for correct client IP rate limits behind a proxy, ops must decide whether to adjust that flag carefully. Until then, prefer binding the app to localhost and limiting who can talk to nginx.

### Phase 4 blockers

- No certificate deployed; ports 443/8001 HTTPS closed.
- In-app HTTPS support removed from launcher — external TLS required.
- IP-SAN or internal DNS + trusted CA required for .NET validation.
- Until TLS is ready, lab E2E may use **Development** agent mode against `http://192.168.1.128:5173/` on an isolated test laptop only — not for production rollout.

---

## Live E2E status (scenarios)

| Scenario | Status |
|---|---|
| DB schema + migration head | **Ready** (already applied) |
| Code/contract/dashboard alignment | **Ready** in repos |
| Ubuntu API up + health | **Blocked** (service down / unreachable) |
| Admin auth + agent APIs live | **Blocked** (depends on API up) |
| Agent enroll / heartbeat / location | **Blocked** (depends on API + HTTPS or lab Dev mode) |
| HTTPS Production agent URL | **Blocked** (cert + reverse proxy) |

---

## Immediate next actions for IT/ops

1. SSH to `192.168.1.128` and `sudo systemctl status asset-management.service`.
2. If inactive, restart during a maintenance window; confirm `curl http://127.0.0.1:5173/api/health` → `{"status":"ok","database":"up"}`.
3. Deploy latest backend/frontend that includes location-source normalization if the VM checkout is behind.
4. Decide production agent base URL port (**5173 via HTTPS proxy** vs dedicated **8001** TLS).
5. Install IP-SAN/DNS certificate + Windows trust; only then set agent Production HTTPS URL.
6. Restrict PostgreSQL to Ubuntu only.
7. Run one-laptop procedure from `e2e-windows-agent-integration.md` §13.

---

## Authorization gate

This audit did **not**:

- Run `alembic upgrade` (unnecessary — already at head; still require backup before any future upgrade)
- Restart or start AMS on Ubuntu
- Change firewall / `pg_hba.conf`
- Disable TLS verification
- Create duplicate APIs, tables, or services
