# Testing report — 26 November 2026

All automated tests ran against **local disposable PostgreSQL databases on 127.0.0.1** (`asset_tracking_test` and per-revision migration databases). The test setup refuses any remote host and the database name `asset_tracking`. No real email was sent and no request reached TasQBerry: the mail sender and TasQBerry are replaced by fakes in the tests.

## Results

| Suite | Result |
|---|---|
| Backend, full run (`pytest`) | **786 passed, 0 failed** (24 min) |
| Backend, read-only write-route sweep (added after the full run started) | **1 passed** |
| Frontend unit/component tests (`vitest run`) | **207 passed** (26 files) |
| Frontend type check + production build (`npm run build`) | Passed (bundle-size advisory only) |
| Frontend lint (`oxlint`) | 10 warnings, all in files that existed before this work (13 at the start) |

Earlier full run in this session: 752 passed, 9 failed — all 9 were migration-head checks broken because a new migration file was added while that run was in progress; they pass now.

## New automated tests by feature

| Feature | Tests | Covers |
|---|---|---|
| 8 Audit trail | `test_audit_trail.py` (12), `test_audit_log_migration.py` (4) | one record per action with actor/source, old → new, reason rules, DB refuses UPDATE/DELETE, no API to change records, refused actions write nothing, filters and Excel export, module access, legacy copy once, downgrade refusal |
| 4 AI spend | `test_ai_spend.py` (7), `test_ai_spend_migration.py` (2) | totals equal a hand calculation for five tools, by tool/department/trend/renewals, new tool appears at once, view-only users read but cannot write, module needs access, export sheets |
| 5 Photo proof | `test_inspections.py` (10), `test_files_inspections_migration.py` (3) | return/repair refused without photos, too few photos, non-images, resize + checksum + verify, inspections and photos cannot be changed/deleted, reuse refused, before/after comparison, smaller items and consumables, admin-only rules, access control |
| 3 Vendor email | `test_vendor_emails.py` (10), `test_vendor_emails_migration.py` (2) | draft uses vendor repair address and reference, history and audit, recipient restriction, 3 attempts then failed + IT alert, 2 reminders then escalation, "vendor replied" stops reminders, quotation to sales addresses, template rules, no password stored, vendor field validation |
| 9 Approvals | `test_approvals.py` (15), `test_approval_migration.py` (3) | example rules then admin rules, amount validation, single-level, multi-level in order, self-approval refused unless allowed, outsiders refused, reject needs comment and stops, send back → edit → resubmit (history kept), duplicate approval and submission refused, approved request locked, cancel with reason, disposal blocked until approved, reminder then escalation to backup, reminders switch, supporting documents and their access, reason required; DB constraints, user deletion keeps the request |
| 1 TasQBerry | `test_tasqberry.py` (12), `test_tickets_migration.py` (3) | switched off, bad/tampered/stale signatures logged without body, match by asset code/serial/employee/manual, duplicate deliveries, held → sent after configuration, retries → failed → manual retry, no update loop, comments once, admin-only settings, ticket rules; unique keys in the DB |
| 6 Invoice import | `test_invoice_import.py` (9), `test_invoice_migration.py` (2) | real PDF read into one row per unit, approval creates assets once and records who, duplicate file and invoice number, existing serials/future dates block approval, corrections kept with original reading, scanned PDF → manual, reject, PDF-only and original kept, access control, requirement form PDF; applied-once unique index |
| Permissions | `test_read_only_sweep.py` (1) | every POST/PUT/PATCH/DELETE route refuses an account with read access to every module |
| Safety | `tests/unit/test_database_safety.py` (extended) | the email job never starts when a development process points at the company database |
| Frontend | `Approvals.test.tsx` (3), `assetEdits.test.ts` (3), updated `AssetDetail.test.tsx`, `Assets.test.tsx` | waiting list, approve with comment, reject needs comment, sensitive-edit detection, found reason, delete reason |

## Browser verification (manual, local database)

Run on a throwaway database built from `schema.sql` with demo data (127.0.0.1, dropped afterwards), API on port 8011, web on 5184, SMTP pointed at nothing.

| Screen | Result |
|---|---|
| Sign-in, dashboard, menu | New modules shown: Invoice import, AI spend, Tickets, Approvals, Audit log |
| Approvals | Empty states; new procurement request created → `AM-APR-00001`, chain picked by amount (3 steps), due date skipped the weekend, no Approve button for the requester |
| AI spend | Tiles, chart, tables render (no AI tools in demo data) |
| Audit log | Filters, records with IST times; asset **Audit trail** shows old → new |
| Returns via asset page | Condition-check box shown as Required; dialog with photo slots and checklist; saving a return without a check is refused by the server with a clear message, and no audit record is written |
| Repairs | Repair created; **Email vendor** preview filled with vendor address, `[AM-REP-00001]` subject and body — **not sent** |
| Settings (Approval rules, Asset policies, Email, Integrations) | Approval rules editor, condition-check rules (saved), email panels, TasQBerry panel load; checked at 1366 px width |
| Tickets, Invoice import | Lists, tabs and empty states render |
| Console / network | No failed API calls after sign-in (all 200/201/204); no server errors in the API log. Earlier errors in the console came from a test login on a reserved domain (`.test`), fixed by using `example.com` |

Not covered in the browser: uploading photos and invoice PDFs (the test browser cannot attach files — covered by the API tests with real images and PDFs), and approving as a second user (covered by API tests).

## Production rehearsal

See `DATABASE_MIGRATION_GUIDE.md`: today's production backup restored locally, all seven migrations applied, data counts unchanged, 673 history rows copied once, guard triggers active, production-mode startup succeeded. Production itself was only read (read-only session), never written.

## Known gaps

- No load or concurrency test beyond the existing allocation and row-lock tests.
- Invoice reading accuracy measured only on generated invoices.
- TasQBerry verified only against a mock; real email delivery not verified (by design).

## 27 November 2026 — navigation restructure

No database or migration change. Production was not touched.

| Suite | Result |
|---|---|
| Backend, full run (`pytest`, local test DB) | **791 passed, 0 failed** (26 min; 786 + read-only sweep + 4 new) |
| Frontend (`vitest run`) | **225 passed** (27 files; 207 before) |
| Frontend type check + build | Passed |
| Frontend lint (`oxlint`) | 10 warnings, same files as before; none in changed code |

New tests:

| Test | Covers |
|---|---|
| `test_contextual_lists.py` (4) | approvals and tickets listed for one asset; the type chosen on Add asset fills unclassified invoice units; unknown type refused |
| `navigation.test.ts` (5) | sidebar entries and groups; moved features have no entry; Audit log only with access; AI-spend-only and invoice-only people land on the right sub-page |
| `access.test.ts` (+2) | landing page and module addresses for modules inside other areas (fixes a redirect loop for AI-spend-only accounts) |
| `AssetForm.test.tsx` (+4) | Add asset offers entering details or an invoice PDF; deep link; view-only invoice access; no invoice choice without access |
| `AssetDetail.test.tsx` (+3) | request progress on the asset page; no panel when nothing requested; disposal request opens in place |
| `Settings.test.tsx` (+4) | Admin tabs, tab from the address, switching, nothing for non-Admins |

Browser check (throwaway local database on 127.0.0.1, dropped afterwards):
- grouped sidebar at desktop and phone width;
- Add asset → From an invoice PDF → review → **Register 2 assets** (status "Assets created");
- asset page → Request disposal → submitted in place, panel shows "Waiting for IT Head · due 01/12/2026";
- Software → AI spend tab;
- every Settings tab;
- `/ai-spend` and `/invoices/1` redirect to their new addresses;
- an AI-spend-only user lands on Software → AI spend; Software, Add asset and Audit log redirect them back; Settings shows only their profile;
- no server errors; no page wider than the window (two width bugs in the invoice review and Settings fixed).

## 27 November 2026 — final QA and production readiness

| Check | Result |
|---|---|
| Backend full suite (local `asset_tracking_test`) | **802 passed, 0 failed** (31 min; 791 + 11 new) |
| Frontend tests | **265 passed** (29 files; 225 + 40 new) |
| Type check, build | Pass. The build warns that the bundle is 606 kB. |
| Lint | 0 errors, 10 warnings (unchanged) |
| Browser smoke test | Pass. Run on throwaway `asset_tracking_browser`, dropped afterwards. |

New tests:

- `test_invoice_asset_link.py` (8): link to the invoice, PDF permission, single unit, per-unit invoice line, delete protection.
- 3 in `test_approvals.py`: replacement chain and history, rejection reason, working-day due dates. (Superseded on 1 Dec 2026: replacement needs no approval; see `APPROVAL_WORKFLOW_GUIDE.md`.)
- `App.routes.test.tsx` (36): landing page per role, old addresses, redirect loops.
- `SourceInvoice.test.tsx` (2) and 2 in `AssetDetail.test.tsx`.

Browser, as Admin:

- `/invoices/1` → `/assets/invoices/1`.
- **Register 2 assets**, then the asset page shows "Registered from invoice QS/2026/7001", and **View invoice** opens the original PDF.
- Deleting that asset is refused with "use Dump".
- `/ai-spend` and `/invoices` redirect.
- Settings → Integrations shows "Switched off".
- Settings → Email shows SMTP host `smtp.invalid` and an empty outbox.

Browser, as other users:

- Asset read-only user: sees the invoice reference but no PDF buttons; `/assets/invoices/1` → `/`.
- AI-spend-only user: lands on `/software/ai-spend`; `/software` sends them back; no Email settings.

The API log had no server errors (5xx). The console showed only the expected 401s before sign-in. Production was read only (revision and counts), and nothing was written to it. Full report: `FINAL_PRODUCTION_READINESS.md`.

## 9 December 2026 — audit trail

No migration. The company database was not used. These runs used PostgreSQL on `127.0.0.1`, database `asset_tracking_test`. The process environment was pointed at that host for the test run only; `backend/.env` was not changed. This was not a full-suite run.

| Suite | Result |
|---|---|
| `test_audit_coverage.py`, `test_audit_trail.py`, `test_invoice_import.py`, `test_approvals.py` | **58 passed, 0 failed** |
| `test_audit_log_migration.py`, `test_audit_migration.py`, `test_email_failure_alerts.py`, `test_ai_spend_usage.py`, `test_users_api.py`, `test_photo_evidence.py`, `test_inspections.py` | **107 passed, 0 failed** |
| `AuditLog.test.tsx` (5), `AssetDetail.test.tsx` (21) | **26 passed, 0 failed** |
| Frontend type check and production build (`npm run build`) | Passed |

`test_audit_coverage.py` checks the audit row itself: actor, source, old and new values, required reasons, a refused action writing nothing, an audit insert failure rolling the assignment back, email jobs naming the person who queued the email, the actor snapshot after the user is deactivated and deleted, the Assets-read history policy, and the history and export caps. There is no configured backend type checker. The full backend and frontend suites were not re-run on 9 December. They were re-run on 10 December; see the next section.

## 10 December 2026 — full regression

Task 8 was complete in development before this run. No source file was changed to obtain the final pass. No migration was created. The company database was not contacted, and `backend/.env` was not changed. The code under test is the tree later committed as `44308fb` (11 December 2026, parent `e3b6063`). This section itself is not in that commit.

The pytest process used `DB_HOST=127.0.0.1` and `DB_NAME=local_scratch`. The safety guard accepts that host and refuses the database name `asset_tracking`. The test fixtures then open `asset_tracking_test` on `127.0.0.1`. Before the suite, that connection was confirmed (`current_database()` was `asset_tracking_test`, server address `127.0.0.1`).

Command, from `backend`:

```powershell
$env:DB_HOST='127.0.0.1'; $env:DB_NAME='local_scratch'; python -m pytest -q --tb=line -ra
```

The first run finished in 53 min 28 s with exit code 1: **1,272 passed, 3 failed, 0 skipped, 0 errors**, and 1 warning. The three failures were `test_health_ok_when_database_is_up`, `test_unauthenticated_requests_do_not_refresh_a_session` (both `GET /api/health` returned 503), and `test_this_process_uses_a_local_database_without_read_only_mode`. Those checks open the application engine, which follows `DB_NAME`. The database `local_scratch` did not exist on this machine, so the connection failed. They do not exercise the audit-trail changes. The other 1,272 tests had already run against `asset_tracking_test`.

An empty database named `local_scratch` was then created on `127.0.0.1` only. It had no public tables. The same three tests were rerun and **3 passed**. The same full command was run again.

| Check | Result |
|---|---|
| Backend, second full run (same command) | **1,275 passed, 0 failed, 0 skipped, 0 errors** (50 min 31 s, exit code 0) |
| Frontend (`npx vitest run`, from `frontend`) | **41 files passed, 383 tests passed, 0 failed** (58.20 s, exit code 0) |
| Type check (`npx tsc -b --pretty false`) | Passed (exit code 0) |
| Production build (`npm run build`, which is `tsc -b && vite build`) | Passed (exit code 0) |

Warnings, none of which failed a test:

- Backend, both full runs: Starlette reports that using `httpx` with `starlette.testclient` is deprecated.
- Frontend: Vite reports that `configLoader: 'native'` does not support the current config import; jsdom reports `Not implemented: navigation to another Document` and `Not implemented: Window's scrollTo()`; npm reports an unknown `devdir` env config.
- Production build: the main chunk is larger than 500 kB (`dist/assets/index-Dyk5Zk1C.js`, 643.93 kB).

The earlier sections of this file (26 Nov, 27 Nov and 9 Dec) stay as the historical record of those days. This section is the latest complete regression.

