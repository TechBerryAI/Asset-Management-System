# TasQBerry integration guide (plan item 1)

**Status: our side is built and tested against a mocked TasQBerry. It is not live.** TasQBerry does not yet send webhooks or accept status updates from other systems, so the live integration needs work from the TasQBerry team (listed at the end).

## What was checked in the TasQBerry code

The TasQBerry repository on this machine (`Documents/GitHub/Ticket_Management`) was read, not changed:

| Finding | Where |
|---|---|
| Ticket statuses: `OPEN`, `IN_PROGRESS`, `ON_HOLD`, `COMPLETED`, `REOPENED`, `FORWARDED` (`RESOLVED`/`CLOSED` are normalised to `COMPLETED`) | `backend/app/domain/workflow.py` |
| Severity is calculated (`P1`–`P4`) from `impact` (`SERVICE_DOWN`, `MULTIPLE_USERS`, `SINGLE_USER`, `INFORMATIONAL`) and `urgency` (`IMMEDIATE`, `HIGH`, `NORMAL`, `LOW`) | `routes/tickets.py`, `utils/policy.py` |
| Ticket fields include `title`, `description`, `employeeId` (static employee id), `employeeName`, `site`, `departmentId`/`departmentCode` | `routes/tickets.py` (`TicketCreate`) |
| No asset fields, no "asset issue" category | — |
| No outbound webhooks for tickets (the only webhook setting is for SRE alerts) | `config.py`, `services/sre_alerting_service.py` |
| `/api/integrations` is Zimbra email ingestion, not a general integration API | `routes/integrations.py` |
| Users authenticate with JWT; scheduler routes use an `x-internal-job-token` header | `routes/internal_jobs.py` |

Nothing below invents a TasQBerry endpoint. Where TasQBerry must add something, it is marked **(TasQBerry to build)**.

## How it works

```
Employee reports an issue in TasQBerry
  → TasQBerry POSTs a signed event to Asset Management         (TasQBerry to build)
  → Asset Management checks the signature and the event id (duplicates are recorded once)
  → finds the asset: asset code → serial number → the one asset the employee holds
  → opens ticket AM-TKT-00001 (or adds to the existing one for that TasQBerry ticket)
  → IT works the ticket here: diagnosis, vendor repair (item 3); a replacement needs no approval, and a new item is a separate Procurement request (item 9)
  → every status change here is queued for TasQBerry, retried, and logged
  → TasQBerry receives the status at its endpoint                (TasQBerry to build)
```

Rules built in:
- One Asset Management ticket per TasQBerry ticket (database unique key on system + ticket id).
- One record per inbound event (unique key on system + event id); a redelivery returns `duplicate`.
- Asset Management owns the ticket status after creation; TasQBerry owns the employee's comments. The one exception: `REOPENED` from TasQBerry moves a resolved ticket back to *Under diagnosis*.
- A change that came from TasQBerry is never sent back to TasQBerry (no update loop).
- Only the fields we use are stored; the employee email is used for matching and then dropped.

## Inbound contract (proposed — agree with the TasQBerry team)

`POST /api/integrations/tasqberry/events` on the Asset Management server.

Headers:

| Header | Value |
|---|---|
| `X-TasQBerry-Event-Id` | Unique id of this event (a retry of the same event reuses it) |
| `X-TasQBerry-Timestamp` | Unix seconds; refused if more than 5 minutes off |
| `X-TasQBerry-Signature` | `sha256=` + hex HMAC-SHA256 of `"<timestamp>." + raw body` with the shared secret |

Body:

```json
{
  "event": "ticket.created | ticket.updated | ticket.status_changed | ticket.comment_added",
  "occurredAt": "2026-11-26T10:15:00+05:30",
  "ticket": {
    "id": "TQ-1001",
    "title": "My laptop is not starting",
    "description": "No power light since this morning",
    "status": "OPEN",
    "severity": "P2",
    "impact": "SINGLE_USER",
    "urgency": "HIGH",
    "employeeId": "EMP0125",
    "employeeName": "Rahul Sharma",
    "employeeEmail": "rahul@company.com",
    "departmentCode": "ENG",
    "assetCode": "AST-LAPTOP-00045",
    "serialNumber": "ABC123",
    "url": "https://tasqberry.company/tickets/TQ-1001"
  },
  "comment": { "id": "c-77", "author": "Rahul Sharma", "body": "Still not working" }
}
```

Responses: `200 {"status": "processed" | "duplicate", "ticket_no": "AM-TKT-00001"}`, `401` bad signature, `400` missing event id, `422` wrong format, `503` integration switched off. A `500` means the event was logged as failed and can be resent with the same event id.

## Outbound contract (proposed — TasQBerry to build)

Asset Management POSTs to `<TasQBerry URL><status path>` (both set in Settings → Integrations → TasQBerry):

Headers: `Authorization: Bearer <TASQBERRY_API_TOKEN>`, `X-AssetManagement-Timestamp`, `X-AssetManagement-Signature` (same HMAC scheme), `X-AssetManagement-Event-Id`.

```json
{
  "externalTicketId": "TQ-1001",
  "assetManagementTicketNo": "AM-TKT-00001",
  "status": "IN_PROGRESS",
  "assetManagementStatus": "IN_REPAIR",
  "comment": "Sent to Dell for screen replacement",
  "resolution": null,
  "occurredAt": "2026-11-26T05:00:00+00:00"
}
```

Any 2xx counts as delivered. Otherwise it is retried after 1, 5, 15 and 60 minutes (attempts configurable, default 5), then shown as **Failed** with a Retry button. Until the URL, path and token are set, updates are **Held** (kept, not sent) and released automatically once configured (hourly reconciliation).

## Status mapping (default, editable by an Admin)

| Asset Management | Shown in TasQBerry |
|---|---|
| New | OPEN |
| Under diagnosis | IN_PROGRESS |
| Sent to vendor | IN_PROGRESS |
| In repair | IN_PROGRESS |
| Waiting for approval | ON_HOLD |
| Resolved | COMPLETED |
| Closed | COMPLETED |

Priority from TasQBerry: P1 → Critical, P2 → High, P3 → Normal, P4 → Low (urgency is used if no severity is sent).

## Configuration

`backend/.env` (never in the database):

```
TASQBERRY_WEBHOOK_SECRET=<long random shared secret>
TASQBERRY_API_TOKEN=<token TasQBerry issues for Asset Management>
```

Settings → Integrations → TasQBerry: switch on, TasQBerry URL, status path, health path, timeout, attempts, status mapping, **Test connection**, sync history with failed/held filters and **Retry**.

Screens: **Tickets** (Open / Needs asset match / All), ticket page (asset, serial, warranty, department, TasQBerry link, status change, match asset, link repair, activity).

## What the TasQBerry team needs to provide

1. Agreement on which TasQBerry tickets count as asset issues (a category or a flag) and add optional `assetCode` / `serialNumber` fields to the ticket form.
2. An outbound webhook on ticket create, update, status change and comment, in the format above, signed with the shared secret, retried with the same event id on failure.
3. An endpoint that accepts the status update above, authenticated by bearer token and signature, and applies it to the ticket.
4. Confirmation that `employeeId` equals our `employees.employee_code` (used for matching).
5. A test (staging) TasQBerry instance and a test secret/token for an end-to-end run before go-live.

## Tests

`backend/tests/integration/test_tasqberry.py` (12 tests, mocked TasQBerry): switched off, bad/tampered/stale signatures, matching by code/serial/employee, duplicate deliveries, held → sent after configuration, retries then failed then manual retry, loop prevention, comments stored once, admin-only settings, ticket rules. `test_tickets_migration.py` covers the tables.
