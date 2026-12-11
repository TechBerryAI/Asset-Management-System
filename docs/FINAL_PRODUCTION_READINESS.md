# Final production readiness report — 27 November 2026

> **Update 11 December 2026 (documentation correction).** Statements below that an earlier review found outdated stay marked with their date. This is a development-complete position. It is not a production deployment, and production is not claimed to be ready.
>
> - **Git (read-only check, 11 Dec 2026):** HEAD is `44308fbfe1dc22bc09f9d4c89b690ba8cd72387e` (`Expand audit coverage and protect audit output`). Its parent is `e3b6063` (pull requests #35 and #36). Tasks 3, 4, 5, 6 and 9 are in `e3b6063`. The Task 7 report and the Task 8 code and tests are in `44308fb`. The local `origin/Radheshyam` ref pointed at `44308fb`; the local `origin/production` ref still pointed at `e3b6063`. The 11 December documentation correction records that Git state and the 10 December regression. **Committed is not deployed:** no deployment to the VM is recorded.
> - **Migrations:** the single Alembic head in the repository is `a9d4b7e1c3f5`. The company database was last recorded at `d4f6a8c0e2b5` (1 Dec 2026, not re-read, not verified on 11 Dec). If that record is still true, `e6b8c0d2f4a7` (Task 3), `f7a3c1e9b5d2` (Task 4) and `a9d4b7e1c3f5` (Task 6) are pending, in that order (section E; section J, step 6). None is recorded as applied. Run `alembic current` before planning or applying them.
> - **Tests:** the latest full regression is 10 Dec 2026 (section A2): backend 1,275 passed, frontend 383 passed, typecheck passed, production build passed. Sections A and C remain the 27 Nov 2026 results and are historical.
> - **Disposal approval** is optional and off by default (since 1 Dec 2026), so B2 is no longer a blocker unless an Admin switches it on.
> - **Approvals** use configured chains with named approvers (Operations, then Accounts for purchases): no built-in chains, no amount tiers, no automatic backup or escalation, first response wins.
> - **Photo evidence** is photos plus one overall condition (no checklist, no camera slots), for the IT Admin department only; the rules can be changed by the Admin role or the IT Admin department.
> - **OCR** (RapidOCR) is implemented in development and not deployed to production.

> **Update 3 December 2026 (plan item 6, invoice PDF import).** The Alembic head is now `a9d4b7e1c3f5` (four nullable columns on `invoice_imports`: `due_date`, `cgst`, `sgst`, `igst`; additive, idempotent; the downgrade refuses while any import holds a value there). It has been run only on local scratch databases and is **not applied to the company database**, which was recorded at `d4f6a8c0e2b5` that day and has not been re-read: apply `e6b8c0d2f4a7`, `f7a3c1e9b5d2` and `a9d4b7e1c3f5` in that order only after `alembic current` confirms the starting revision, with `alembic upgrade head`, before the new code starts. Where the text below says the head is `f7a3c1e9b5d2`, read `a9d4b7e1c3f5`.

> **Update 2 December 2026 (plan items 9 and 3).** The Alembic head is now `f7a3c1e9b5d2` (the approval rules, the failed-email alert and the AI spend usage ledger were finished after this document was written). The company database was recorded at `d4f6a8c0e2b5` (not re-read); two revisions were **not applied there yet** as of that date, in this order: `e6b8c0d2f4a7` (who sent each email, so a failed vendor email is reported to that person only) and `f7a3c1e9b5d2` (one new table, `software_usage_entries`, the monthly usage of usage-based software plans that AI spend reads). Revisions after `e1b5c9d3f7a2`: `a9c3e5f7b1d4` departments, `b7d4f6a8c2e1` IT Admin department and designations, `c3e5a7b9d1f4` quotations and orders, `d4f6a8c0e2b5` company holidays (applied, now unused), `e6b8c0d2f4a7` email sender and alert guard, `f7a3c1e9b5d2` monthly usage of usage-based software plans. All are additive. See [`APPROVAL_WORKFLOW_GUIDE.md`](APPROVAL_WORKFLOW_GUIDE.md) for the steps, including the new `APP_BASE_URL` setting. Where this document says the head is `e1b5c9d3f7a2`, read `f7a3c1e9b5d2`.

Branch `Radheshyam`. On 27 November 2026, when this report was written, all work was uncommitted. Tasks 3, 4, 5, 6 and 9 have since been committed in `e3b6063`, and Task 7 and Task 8 in `44308fb` (see the 11 December 2026 update above). Scope: QA of plan items 1, 3, 4, 5, 6, 7, 8 and 9 after the navigation restructure. Item 2 (location tracking) stays on hold. No production data was changed during this QA. The only production access in the 27 November QA was read-only queries (`default_transaction_read_only=on`). The 10 December regression did not contact the company database.

**Verdict (27 November 2026, historical): the code is ready. Go-live is not.** Two blockers remained, and neither is a code defect (the second has since been resolved, see B2). The 11 December 2026 position is the same on deployment: Tasks 3–9 are complete in development, in commits through `44308fb`, and production is not deployed and is not claimed to be ready. The local `origin/production` ref was still `e3b6063`.

1. The release must be deployed to the VM. The VM's old code cannot start against the migrated database.
2. You must choose a disposal approval setting. (27 Nov 2026: with the single production account Dump would otherwise have been impossible. Since 1 Dec 2026 disposal approval is off by default, so this is no longer a blocker; see B2.)

## A. Test results (27 November 2026, historical)

These are the results recorded on 27 November 2026, before the December changes to items 3, 4, 5, 6 and 9. They are historical. The current full-suite result is section A2.

| Check | Result |
|---|---|
| Backend full suite (local test DB `asset_tracking_test`) | **802 passed, 0 failed** (31 min; 791 before this QA + 11 new) |
| Frontend tests (vitest) | **265 passed, 0 failed** (29 files) |
| Type check (`tsc -b`) | Pass |
| Production build (`npm run build`) | Pass. One warning: the main bundle is 606 kB (gzip 164 kB). |
| Lint (`oxlint`) | 0 errors. The same 10 warnings as before, all "fast refresh" hints that only affect development. |
| Browser smoke test | Pass. Run on a throwaway local database (`asset_tracking_browser`), dropped afterwards. See section C. |

## A2. Full regression (10 December 2026)

This is the latest complete run. It used PostgreSQL on `127.0.0.1` only. The pytest process was pointed at host `127.0.0.1` and database name `local_scratch`, and the test fixtures then opened `asset_tracking_test`. The company database was not contacted. `backend/.env` was not changed. No migration was applied to a company database. The first full backend run failed three connection checks because the empty local database `local_scratch` did not exist; after that empty database was created on `127.0.0.1`, the complete suite was run again and passed. Detail, including the warnings, is in `TESTING_REPORT.md`.

| Check | Result |
|---|---|
| Backend full suite (`python -m pytest -q --tb=line -ra`) | **1,275 passed, 0 failed, 0 skipped, 0 errors** (50 min 31 s) |
| Frontend full suite (`npx vitest run`) | **41 files passed, 383 tests passed, 0 failed** |
| Type check (`npx tsc -b --pretty false`) | Passed |
| Production build (`npm run build`, which runs `tsc -b && vite build`) | Passed. The existing chunk-size advisory remains (main bundle about 644 kB). |

New tests added in the 27 November 2026 QA (historical; they are already inside the 10 December totals):

**Backend (11):**
- `test_invoice_asset_link.py`, 8 tests: the asset links back to its invoice; PDF permission; a single-unit invoice; each unit keeps its own invoice line; delete protection.
- `test_approvals.py`, 3 tests: replacement from an asset with its approval history; rejection reason reaches the requester; due dates count working days only. (Superseded on 1 Dec 2026: replacement needs no approval; see `APPROVAL_WORKFLOW_GUIDE.md`.)

**Frontend (40):**
- `App.routes.test.tsx`, 36 tests: every role lands on a valid page, old addresses redirect, and no redirect loops.
- `SourceInvoice.test.tsx`, 2 tests.
- `AssetDetail.test.tsx`, 2 new tests.

## B. Navigation verification

| Requirement | Verified | How |
|---|---|---|
| Assets → registration and invoice workflow | Yes | Add asset has "Entering details" and "From an invoice PDF". Review is at `/assets/invoices/:id`, past imports at `/assets/invoices`. Invoice import has no sidebar entry. |
| Software → AI spend | Yes | It is a tab of Software. An AI-spend-only user's "Software" entry opens straight on it. |
| Lifecycle → Assignments, Returns, Repairs, Tickets | Yes | `NAV_GROUPS` (`navigation.test.ts`) and browser. |
| Oversight → Approvals, Reports, Audit log | Yes | Audit log appears only with Audit access. |
| Settings → configuration only | Yes | Tabs: Profile, Users, Approval rules, Asset policies, Email, Integrations. The last five are Admin-only (Asset policies can be changed by the Admin role or the IT Admin department, decision 3 Dec 2026; on 27 Nov it was the IT Admin department only. Everyone else sees it read only). Email and Integrations also show the outbox and sync history, which is admin monitoring (see L4). |
| No duplicate sidebar entries | Yes | 13 entries in 4 groups, each a different page. |
| Old routes redirect | Yes | `/ai-spend` → `/software/ai-spend`, `/invoices` → `/assets/invoices`, `/invoices/:id` → `/assets/invoices/:id`, unknown address → `/`. Checked by automated test and in the browser. |
| No redirect loops | Yes | Tested with the real route table. Each of the 14 single-module users lands on its own page. 8 role profiles each visit 32 addresses. A loop would crash the test ("Maximum update depth exceeded"). The module-to-page map is also checked to cover every module, so a new module without a page fails the test. |
| No duplicate forms, components or workflows | Yes | One component per workflow, reused everywhere (table below). No orphaned page or component files. Exactly one file-upload input per kind of file. |

| Workflow | Single component | Used on |
|---|---|---|
| Approval request | `ApprovalRequestForm` | Approvals, approval page (the asset page and ticket page buttons were removed on 1 Dec 2026) |
| Condition check with photos | `ConditionCheck` | Returns, Repairs, asset page |
| Vendor email | `VendorEmail` | Repairs, Vendors, vendor page |
| Invoice upload | `InvoiceUploadButton` (in `InvoiceStart`) | Add asset, Invoice imports |
| Bills and warranty files | `AttachmentDropzone` | Asset page, asset form, software page |
| Audit timeline | `AuditTimeline` | Asset page, Audit log |

## C. Feature integration verification

| Feature | What was verified | Evidence |
|---|---|---|
| **Invoice import** (6) | Single asset, multiple assets, asset type chosen on Add asset, review and correction, validation, registration (once only), rejection, link to the original invoice | `test_invoice_import.py` (9), `test_contextual_lists.py` (2), `test_invoice_asset_link.py` (8). Browser: a 2-unit invoice was registered; the asset page shows "Registered from invoice QS/2026/7001", and **View invoice** opens the original PDF. An asset-only user sees the reference but not the PDF. |
| **Approvals** (9) | Disposal, replacement, approval history, rejection with reason, due date in working days, reminder then escalation to backup (removed on 1 Dec 2026: a late request is resent), reminders switchable, self-approval blocked unless an Admin allows it, duplicate approval refused, disposal blocked until approved (only while disposal approval is switched on; off by default since 1 Dec 2026) | `test_approvals.py` (18). The asset page panel is covered by frontend tests. |
| **Photo evidence** (5) | Return and repair dispatch refused without photos; minimum photo count; one check used once; resizing, checksum and verification; checks cannot be edited. As written on 27 Nov 2026 this row also covered a checklist, rule changes by IT Admins only and checks open to people with lifecycle access. Current: no checklist (photos plus one overall condition), photo evidence for the IT Admin department only (2 Dec 2026), photo rules changed by the Admin role or the IT Admin department (3 Dec 2026) | `test_inspections.py` (10). Rules screen at Settings → Asset policies (browser). |
| **Vendor communication** (3) | SMTP settings never hold the password; templates (Admin only); outbox; 3 attempts then failure plus one alert to the person who sent the email (never a shared mailbox); 2 reminders then escalation; a reply stops reminders; recipients limited to the vendor and company addresses | `test_vendor_emails.py` (10), all with a mock mail sender. **No real email was sent.** In the browser run the SMTP host was `smtp.invalid` and the outbox stayed empty. |
| **TasQBerry** (1) | Off by default. When off, every inbound event is refused. Status updates are held until it is configured. Signed requests and replay protection. No invented external API. | `test_tasqberry.py` (11). On 27 Nov 2026 production had no saved setting, so it was off. Browser: "Switched off · Webhook secret missing · Status updates are held". |
| **Audit log** (8) | Actor from the sign-in, server timestamp, old and new values, reason required for sensitive changes, refused action writes nothing, rows cannot be updated or deleted (database triggers), no API to change them, per-asset history, admin log with filters and export, Audit module read-only. History is capped at the newest 2,000 and export at 50,000, and both say so when records are left out. Triggers do not stop `TRUNCATE` or a database owner. No purge: five-year retention is selected, but archive or deletion is not authorised. `audit_events` stays separate. Assets read can still open one asset's history. | `test_audit_trail.py` (12), `test_audit_coverage.py` (16), `test_audit_log_migration.py` (4). No new migration. On 27 Nov 2026 the production triggers `trg_audit_log_no_update` and `trg_audit_log_no_delete` were present. |
| **AI spend** (4) | Totals, read-only module, presets | `test_ai_spend.py` (7). Browser: the viewer lands on AI spend. |

## D. Security and permission verification

| Profile | Sidebar | Lands on | Checked |
|---|---|---|---|
| Admin | All 13 entries | Dashboard | Tests and browser |
| Asset user (Assets, Assignments, Returns, Repairs; reads Employees, Vendors) | Dashboard, Assets, Assignments, Returns, Repairs, Employees, Vendors, Approvals, Settings | Dashboard | Route tests. Cannot open the invoice review, audit log or Settings configuration. |
| Asset read-only | Dashboard, Assets, Approvals, Settings | Dashboard | Browser: cannot add or edit; sees the invoice reference but not the PDF. |
| Accounts (preset) / Marketing (preset) | Software (Subscriptions and AI spend tabs), Approvals, Settings | Software | Route tests. Both presets give AI spend and Software read. |
| AI-spend only | Software, Approvals, Settings | `/software/ai-spend` | Browser: `/software`, `/assets/new` and `/audit` send them back; Settings shows only the profile. |
| Invoices only | Assets, Approvals, Settings | `/assets/invoices` | Route tests |
| No modules | Approvals, Settings | Settings (profile) | Route tests |
| Existing custom roles | — | — | **None existed on 27 Nov 2026.** Production then had one account (Admin, no per-module permissions). |

The server enforces the same rules: a read-only account is refused on every write route (`test_read_only_sweep.py`). Audit and AI spend can never be granted Write. Settings changes are Admin-only. The invoice PDF needs Invoices read. Approvals outside your chain are hidden.

## E. Migration compatibility

| | Revision |
|---|---|
| Production database (`asset_tracking` on 192.168.1.160, PostgreSQL 17.10), read 27 Nov 2026 | **`e1b5c9d3f7a2`** |
| Revision this code expected on 27 Nov 2026 (the single Alembic head then) | **`e1b5c9d3f7a2`** |
| Match on 27 Nov 2026 | **Yes.** No migration was needed then, and none was run. This QA added no migration: the invoice link uses the existing `invoice_import_items.asset_id`. **Superseded: see the table below.** |

### Position on 9 December 2026

| | Revision |
|---|---|
| Alembic head of the current code (read from `backend/alembic/versions`, 11 Dec 2026; one linear chain, one head) | **`a9d4b7e1c3f5`** |
| Company database, last recorded (1 Dec 2026, repeated 2 and 3 Dec; **not re-read on 11 Dec and not a verified current revision**) | `d4f6a8c0e2b5` |
| Pending only if that record is still true, in this order | `d4f6a8c0e2b5` → `e6b8c0d2f4a7` (Task 3) → `f7a3c1e9b5d2` (Task 4) → `a9d4b7e1c3f5` (Task 6, the head) |
| Applied to the company database | **None of the three after `d4f6a8c0e2b5` is recorded as applied.** Confirm with `alembic current` before any upgrade. |

A migration must be applied before the new code starts: the startup guard checks the revision (section J, step 6).

Production data as read on 27 November 2026 (unchanged since the 26 November migration at that date; not re-read since):

- Assets 261, asset history 673, audit log 673, employees 77, vendors 1, users 1.
- 0 invoices, approvals, tickets, emails, files and saved settings.
- The newest audit entry is from 25 Nov 2026, 16:32.

As recorded on 27 Nov 2026, the VM's **old** code expects `c7e4a9b2f1d8`. It will refuse to start until this release is deployed (blocker B1).

## F. File, photo and invoice storage

Every uploaded file is stored **inside PostgreSQL**. Nothing is written to disk: the `upload_dir` setting is unused.

| Table | Holds | Production on 27 Nov 2026 |
|---|---|---|
| `files` | Condition-check photos and thumbnails, invoice PDFs, approval documents. Each has a SHA-256 checksum and a verify endpoint. A trigger blocks changes. | 0 files |
| `asset_attachments` | Purchase bills and warranty cards | 1 file (61 KB) |
| `software_attachments` | Software documents | 0 |

Whole database: 12 MB (27 Nov 2026).

**Backup:**

- `python -m app.backup` runs a full `pg_dump --format=custom` with no table excluded, so it includes every photo, invoice PDF, attachment, the audit log and the settings.
- `--verify` reads the dump back. `--restore-into` restores into a new database and refuses the live one. All three are covered by `test_backup.py`.
- The pre-migration dump is `C:\Users\DELL\Desktop\asset_tracking_2026-11-26_16-47-30_pre-migration.dump`.
- **Nothing schedules backups** (H1).

Each invoice PDF is stored once and shared by every asset made from it; it is not copied onto each asset.

## G. Remaining defects

### Fixed during this QA

| Severity | Issue | Fix |
|---|---|---|
| HIGH | Deleting an Available asset that an approval request, ticket or invoice refers to caused a server error (foreign-key violation, HTTP 500). | Such assets are now treated as in use. The delete is refused with a clear message: retire with Dump. Tested. |
| MEDIUM | An asset registered from an invoice could not show or open its invoice. | The asset page shows "Registered from invoice …" with View, Download and Open the import. No schema change. |
| LOW | Each registered asset's history stored the first invoice line's values, not its own line. | Each unit now stores its own line. Tested with a two-model invoice. |
| LOW | `INVOICE_IMPORT_GUIDE.md` still described the old menu entry and button names. | Updated. |

### Open

| Severity | Issue |
|---|---|
| **BLOCKER** | **B1.** (As of 27 Nov 2026; no later deployment is recorded.) The release is not on the VM, and the old code refuses to start against the migrated database. The VM app (`http://192.168.1.128:5173/api/health`) did not answer from this PC, and no database session comes from it. It may be down right now; this could not be confirmed from here. |
| **Resolved** (was BLOCKER) | **B2.** On 27 Nov 2026 `require_disposal_approval` was on by default, so with one production account Dump would have been impossible. Since 1 Dec 2026 it is **off by default** (checked in code on 9 Dec 2026): Dump needs no request and IT disposes of an asset directly. It matters only if an Admin switches on "Disposing of an asset needs an approved request" in Settings → Approval rules. Then Dump needs an approved Disposal request raised from Approvals, a Disposal chain must be saved, and nobody may approve their own request while `allow_self_approval` is off, so a single account could not approve it. A decision is needed only in that case (see I). |
| HIGH | **H1.** No scheduled backup. Photos, invoices and the audit trail now live only in the database. |
| HIGH | **H2.** After deployment, Returns and Repair dispatch require photos by default: 3 for laptops and desktops, 1 for other tracked items. This changes existing daily work. Keep it, or switch it off until staff are ready (see I). Photo evidence is now **IT Admin only** (department "IT Admin", not the Admin role): anyone else cannot finish a step that needs photos, so every person who returns or repairs assets must be in the IT Admin department, or the rule must be switched off for that step. Changing these rules is for the Admin role or the IT Admin department; that never gives the Admin role access to the photos. |
| HIGH | **H3.** If the VM's `.env` has SMTP credentials (it likely does, for password-reset emails), approval notifications, reminders and failure alerts go out by real email as soon as the release starts. Vendor emails go out only when staff press Send. There is no switch that holds workflow email but keeps password-reset email (see I). |
| MEDIUM | **M1.** A development server on this PC (`127.0.0.1:8001`) ran the then-uncommitted code against the company database (observed 27 Nov 2026, not re-checked), and its session is refreshed every minute. Background jobs are off there by design, but any edit made through it goes to production. |
| MEDIUM | **M2.** TasQBerry is built on our side but stays off. The TasQBerry team has not provided the webhook or status API (a dependency, not a defect). |
| MEDIUM | **M3.** Invoice reading accuracy has not been measured on real vendor invoices. Scanned invoices are read by RapidOCR (`rapidocr-onnxruntime` in `backend/requirements.txt`), which is implemented and tested in development but **not deployed to production**: it reaches the VM only when this release is deployed and the requirements are installed (section J, step 4). |
| MEDIUM | **M4.** The app serves plain HTTP on the internal network, so passwords and sign-in tokens travel unencrypted. This was already the case and is documented in `deployment.md`. |
| LOW | **L1.** The main JavaScript bundle is 606 kB (build warning). Splitting it would speed up the first load. |
| LOW | **L2.** 10 lint warnings, already present before this QA. They only affect development hot reload. |
| LOW | **L3.** iPhone HEIC photos are refused unless `pillow-heif` is installed. Users get a clear message. |
| LOW | **L4.** Settings → Email shows the outbox, and Settings → Integrations shows sync history. These are monitoring screens for Admins, not configuration. Acceptable. |
| LOW | **L5.** The test suite prints one deprecation warning (Starlette `TestClient`). It affects tests only. |
| OPTIONAL | **O1.** People with Assets access but not Invoices see which invoice an asset came from, but cannot open the PDF. This matches the existing invoice permission. A manually uploaded bill, by contrast, opens with Assets access. |

## H. Blockers

1. **B1: deploy this release to the VM.** The code is committed and merged into the `production` Git branch (pull requests #35 and #36, 8 Dec 2026; on 27 Nov 2026 it was not yet committed or authorized). Merging is not deployment: no deployment to the VM is recorded.
2. **B2: resolved 1 Dec 2026, no longer a blocker.** Disposal approval is off by default; decide only if you switch it on (see I).

## I. Required decisions from you

### REQUIRED FROM ME BEFORE GO-LIVE

1. **Deploy.** The branch is committed and merged (8 Dec 2026); say who deploys to the VM and when. This must happen before the VM restarts, and it may already be down (27 Nov 2026 observation).
2. **Disposal approval (B2, now optional).** It is off by default: IT disposes of an asset directly. Either leave it off, or switch on "Disposing of an asset needs an approved request", save a Disposal chain in Settings → Approval rules, and (with one account) pick one:
   - (a) create a second account as approver (name, email);
   - (b) allow self-approval.
   (On 27 Nov 2026 option (c) was to switch the setting off; that is now the default.)
3. **Photo rules (H2).** Keep "Return and Repair dispatch need photos" (3 for laptops and desktops, 1 for other tracked items), or switch them off at go-live.
4. **Email at go-live (H3).** Decide whether production may send real email: internal approval notifications automatically, and vendor emails only when staff press Send. Also give the IT admin address for vendor no-reply escalations.
5. **Backups (H1).** Say who schedules `python -m app.backup` daily on the VM, and where the copies are kept off the machine.

### OPTIONAL / FUTURE

- Approval chains: an Admin saves the chain for each request type in Settings → Approval rules, naming the approvers of each stage (this company's purchase flow: Operations, then Accounts). There are no built-in chains, no amount-based tiers and no automatic backup or escalation; at each stage the first approver to respond decides (first response wins). Until an Admin saves a chain, a request of that type cannot be sent: the application refuses it and names the setting to open.
- Accounts and Marketing view-only users: names and emails. The presets already exist.
- TasQBerry: webhook, status endpoint, shared secret, API token and a test environment, from the TasQBerry team.
- Invoice AI provider decision, about 20 real sample invoices, and the production installation of the OCR engine (RapidOCR, implemented in development and not yet deployed; it is installed with `backend/requirements.txt` at deployment, section J step 4) so scanned invoices can be read.
- Whether Assets users should also open invoice PDFs (O1).
- A separate switch to hold workflow email while keeping password-reset email (H3), if you want to go live without workflow email.
- HEIC support (`pillow-heif`), bundle splitting (L1), HTTPS (M4), and the roadmap in `MARKET_BENCHMARKING.md` (2FA/SSO, QR scanning; proposals only, not approved development tasks).
- Item 2 (location tracking) stays on hold.

## J. Recommended production deployment order

1. **Before the window:**
   - Decide items 2–4 above.
   - Confirm the release includes commit `44308fb` (Task 7 report and Task 8 audit-trail completion) and the 11 December documentation correction. `e3b6063` alone does not include Task 8's final audit behaviour. On 11 Dec 2026 the local `origin/production` ref still pointed at `e3b6063` and was not fetched again. A Git ref named production is not a deployment.
   - Tell users about the 10–15 minute window.
2. **Stop the VM app** if it is running.
3. **Fresh backup:** run `python -m app.backup`, then `python -m app.backup --verify <file>`, and copy the file off the VM.
4. **Get the release:** pull the code, then run `pip install -r backend/requirements.txt` (adds `pypdf==5.1.0`, `pypdfium2==5.15.2` and the OCR engine `rapidocr-onnxruntime==1.4.4`; scanned-invoice reading is not available on the VM until this is done).
5. **Check `backend/.env` on the VM:**
   - `APP_ENV=production` and `DB_*`;
   - `SMTP_*` as decided in item 4;
   - `TASQBERRY_*` empty;
   - `INVOICE_AI_PROVIDER=none`.
6. **Apply the pending migrations, then confirm.** Run `alembic current` first (read-only) and compare it with the last recorded state, `d4f6a8c0e2b5` (1 Dec 2026). Then run `alembic upgrade head` once, after the fresh backup in step 3 and before the app starts, so that `e6b8c0d2f4a7` (Task 3), `f7a3c1e9b5d2` (Task 4) and `a9d4b7e1c3f5` (Task 6, the head) are applied in that order. None of them is recorded as applied to the company database. If `alembic current` shows any other revision, stop and re-plan before changing anything. Afterwards `alembic current` must show `a9d4b7e1c3f5`. (On 27 Nov 2026 this step said to skip the migration because the database was at `e1b5c9d3f7a2`, the head of that day; that is no longer true.)
7. **Start the app** (`node start-vm.js` or the service). The startup guard checks the revision. Then check `http://192.168.1.128:5173/api/health` → `{"status":"ok","database":"up"}`.
8. **Immediately, as Admin**, before staff use it:
   - **Settings → Approval rules:** apply item 2, and save an approval chain for each request type staff will use from day one (purchases, and disposals if switched on). A request type with no saved chain cannot be sent.
   - **Settings → Asset policies:** apply item 3.
   - **Settings → Email:** set the company name and IT admin email.
   - Leave **Integrations** off.
9. **Read-only checks on production**, with no test data:
   - Dashboard loads;
   - an asset page loads;
   - the Audit log shows the startup activity;
   - AI spend, Approvals and Tickets open.
10. **Schedule the daily backup** (item 5).
11. **Later:** TasQBerry (when their API exists), approval chains with named approvers (for any request type not set up in step 8), and the invoice AI provider.
