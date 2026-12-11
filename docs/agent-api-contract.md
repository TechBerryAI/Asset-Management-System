# AMS Windows Agent — API contract

This document is the integration contract for the separate **AMS Windows Agent** (.NET) project.
The agent does **not** automatically pick up backend changes; configure its endpoint paths to match the routes below.

> Location tracking is only “working” after a real Windows Agent has registered, obtained employee consent and Windows location permission, and uploaded a valid location. Until then the dashboard correctly shows that no location is available.

## Base URL

| Environment | Example |
|---|---|
| Local development | `http://127.0.0.1:8001/` (plain HTTP allowed only for agent `Environment=Development`) |
| Production | `https://<ams-host>/` (HTTPS required) |

Configure on the agent:

```powershell
$env:AMS_AGENT_Environment = "Development"
$env:AMS_AGENT_ApiBaseUrl  = "http://127.0.0.1:8001/"
$env:AMS_AGENT_Endpoints__Registration      = "api/agent/v1/enroll"
$env:AMS_AGENT_Endpoints__Heartbeat         = "api/agent/v1/heartbeat"
$env:AMS_AGENT_Endpoints__DeviceInformation = "api/agent/v1/device"
$env:AMS_AGENT_Endpoints__Location          = "api/agent/v1/location"
$env:AMS_AGENT_Endpoints__Configuration     = "api/agent/v1/config"
```

Aliases also exist for heartbeat/location without `v1`:

- `POST /api/agent/heartbeat`
- `POST /api/agent/location`

Prefer the `/api/agent/v1/*` paths in agent configuration.

## Conventions

- JSON, **camelCase** field names on device endpoints.
- Timestamps: ISO-8601 UTC.
- Authenticated device calls: `Authorization: Bearer <device-token>`.
- Headers: `Accept: application/json`, `User-Agent: AMS-WindowsAgent/<version>`.
- Device ID alone is **never** authentication.
- Credentials are opaque (`{serverDeviceId}.{secret}`), stored hashed (bcrypt) on the server. The agent must store the token with DPAPI (or equivalent), never in plain text logs.

## Registration

`POST /api/agent/v1/enroll` — no Bearer token. Proof is the one-time provisioning code.

Request:

```json
{
  "provisioningCode": "ABCD-EFGH-IJKL",
  "device": {
    "deviceId": "3f0c1b52-…",
    "hostname": "LAPTOP-01",
    "manufacturer": "Contoso",
    "model": "Laptop 14",
    "serialNumber": "ABC123",
    "osEdition": "Windows 11 Pro",
    "osVersion": "10.0.26100",
    "osArchitecture": "X64",
    "agentVersion": "1.0.0",
    "collectedAt": "2026-06-01T12:00:00Z"
  }
}
```

Response `200`:

```json
{
  "serverDeviceId": "…uuid…",
  "credential": { "token": "…", "expiresAt": "2027-06-01T00:00:00Z" }
}
```

Errors:

| Status | Meaning |
|---|---|
| 400 | Invalid / expired / used / revoked code (identical message) |
| 409 | Device already registered |
| 429 | Rate limited |

## Heartbeat

`POST /api/agent/v1/heartbeat` — device Bearer required.

```json
{
  "deviceId": "3f0c1b52-…",
  "sentAt": "2026-06-01T12:00:00Z",
  "agentVersion": "1.0.0",
  "pendingEventCount": 0,
  "locationStatus": "allowed",
  "consentNoticeVersion": 1
}
```

`locationStatus`: `notAuthorised` | `unknown` | `allowed` | `denied` | `disabled` | `unavailable`.

Response:

```json
{
  "serverTime": "…",
  "rotatedCredential": null,
  "policy": {
    "locationReportingEnabled": true,
    "locationMode": "periodic",
    "periodicIntervalMinutes": 15,
    "heartbeatIntervalSeconds": 900
  }
}
```

Updates `last_seen_at` / `last_heartbeat_at`. Heartbeat continues even when location permission is denied.

## Device information

`POST /api/agent/v1/device` — device Bearer required.

```json
{ "eventId": "…guid…", "device": { /* same shape as registration device */ } }
```

Acknowledgement: `{ "eventId": "…", "status": "accepted" | "duplicate" }`.

## Location

`POST /api/agent/v1/location` — device Bearer required.

```json
{
  "eventId": "…guid…",
  "deviceId": "3f0c1b52-…",
  "recordedAt": "2026-06-01T11:58:12Z",
  "latitude": 19.076,
  "longitude": 72.8777,
  "accuracyMeters": 25.0,
  "source": "wifi",
  "isApproximate": false
}
```

Rules enforced by AMS:

- Latitude ∈ [-90, 90], longitude ∈ [-180, 180]; `(0,0)` rejected.
- `source` accepts agent wire values (`satellite` / `wifi` / `cellular` / `unknown`) or PascalCase (`Satellite` / `WiFi` / `Cellular` / `Unknown`) and stores the canonical PascalCase name.
- `ip` / `IpAddress` / `obfuscated` are **rejected** (`422`). Approximate `Unknown` readings are also rejected — AMS never stores IP-derived or fabricated coordinates.
- `recordedAt` must not be far in the future or older than `AGENT_LOCATION_MAX_AGE_HOURS` (default 72).
- Rejected with `409` when device `locationStatus` is blocked (`denied` / `notAuthorised` / `disabled`), or server reporting is disabled.
- Duplicate `eventId` → `{ "status": "duplicate" }` (success; safe for offline retries).
- Never fabricates coordinates.

## Configuration

`GET /api/agent/v1/config` — device Bearer required.

```json
{
  "locationIntervalMinutes": 15,
  "heartbeatIntervalMinutes": 15,
  "locationReportingEnabled": true,
  "policy": { … }
}
```

## Credential errors

Top-level envelope (not wrapped in FastAPI `detail`):

```json
{ "error": { "code": "credential_revoked", "message": "…" } }
```

Codes: `credential_revoked` (401/403/410), `credential_invalid` (401), `credential_expired` (401).

## Retry / offline queue

- Retry transient failures: network, timeout, 408, 429, 5xx.
- Do not retry validation 4xx (except as documented) or `409`.
- Deduplicate with stable `eventId`.
- Suggested heartbeat interval: 15 minutes (server policy may adjust).

## Consent and permission

- Employee consent and Windows location permission are collected in the agent UI.
- AMS stores agent-reported `locationStatus` from heartbeats.
- When status is `denied` / `notAuthorised` / `disabled`, current coordinates are cleared from the device row; history is retained per retention policy.
- Heartbeat/device health remain independent of location permission.

## Admin APIs (IT Admin JWT only)

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/agent/devices` | List devices |
| GET | `/api/agent/devices/{server_device_id}` | Device detail |
| GET | `/api/agent/devices/{id}/location` | Latest location (or null) |
| GET | `/api/agent/devices/{id}/location-history` | History (`date_from`, `date_to`, `limit`) |
| POST | `/api/agent/devices/{id}/associate` | `{ "asset_id": n \| null }` |
| POST | `/api/agent/devices/{id}/revoke` | Revoke credential |
| POST | `/api/agent/devices/{id}/disable` | Disable device |
| POST | `/api/agent/devices/{id}/deregister` | Deregister |
| POST | `/api/agent/provisioning-codes` | Issue code (`asset_id`, optional `expires_in_hours`) |
| GET | `/api/agent/provisioning-codes` | List codes |
| DELETE | `/api/agent/provisioning-codes/{public_id}` | Revoke code |

Location history access is audited.

## Privacy

- No stealth tracking; no permission bypasses.
- Configurable retention: `AGENT_LOCATION_RETENTION_DAYS` (default 90).
- Do not hardcode server passwords, admin tokens, or shared secrets.
