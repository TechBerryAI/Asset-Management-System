# Implementation status — 26 November 2026

Branch `Radheshyam`. **All work is uncommitted.** Production database: **migrated to `e1b5c9d3f7a2`** on 26 Nov 2026 at 16:50, after a fresh backup and a rehearsal on a restored copy (see `DATABASE_MIGRATION_GUIDE.md`). The VM still runs the old code and must be updated before its next restart. Item 2 (location tracking) is on hold as requested.

**27 November 2026: navigation restructure.** Features now sit inside the workflow they belong to. Invoice import is part of Assets → Add asset. AI spend is a tab of Software. Disposal requests were raised and tracked on the asset page (the request buttons were removed again on 1 December 2026: IT disposes of or replaces an asset directly). Settings is split into Approval rules, Asset policies, Email and Integrations. The sidebar has 13 entries in four groups, down from 15 flat entries. See `INFORMATION_ARCHITECTURE.md`. No database change.

**27 November 2026: final QA.** An asset registered from an invoice now links back to it: the asset page's Attachments section shows "Registered from invoice …" with View, Download and Open the import. Fixed: deleting an asset that an approval request, ticket or invoice refers to caused a server error; the delete is now refused with "use Dump". Production revision `e1b5c9d3f7a2` matches the code, so no migration is needed. See `FINAL_PRODUCTION_READINESS.md` for blockers, decisions and the deployment order.

**1 December 2026: approval workflow completed (plan item 9).** One rule: whoever first responds to an approval stage wins. Chains name approvers explicitly (no built-in chains, no department or Admin fallback, no amount ranges, no backups or escalation). Admins manage approvers and see the configuration history in Settings > Approval rules. There is no holiday calendar (a late request is resent). Only people in the IT Admin department place purchase orders. Late stages notify the requester, who can resend; an Admin can add an approver. Migration `d4f6a8c0e2b5` (company holidays table) is applied to the company database (now at `d4f6a8c0e2b5`) but the table is unused. Full detail, setup steps and deployment prerequisites: [`APPROVAL_WORKFLOW_GUIDE.md`](APPROVAL_WORKFLOW_GUIDE.md).

## Summary

| Plan item | Implemented | Tested automatically | Tested manually (browser, local DB) | Verified against real external system | Deployed to production |
|---|---|---|---|---|---|
| 8 Audit trail | Yes | Yes | Yes | n/a | No |
| 4 AI expense monitoring | Yes | Yes | Yes (empty data) | n/a | No |
| 5 Photo proof of condition | Yes | Yes | Yes (dialog, refusal; photo upload not possible in the test browser) | n/a | No |
| 3 Vendor emails (SMTP) | Yes | Yes (mock SMTP) | Yes (preview; nothing sent) | **No real email sent** | No |
| 9 Approval workflow | Yes | Yes | Yes (request created, chain and due date) | n/a | No |
| 1 TasQBerry integration | **Our side only** | Yes (mock TasQBerry) | Yes (screens) | **No — TasQBerry has no webhook/status API yet** | No |
| 6 Invoice PDF to asset | Yes (rule-based reader; AI provider slot off) | Yes (generated PDFs) | Yes (screens; upload not possible in the test browser) | Not on real vendor invoices yet | No |
| 7 Market check round 2 | Report written | n/a | n/a | Vendor sources only | n/a |
| 2 Location tracking | On hold | — | — | — | — |

## Item 8 — Audit trail

- Every create/update/delete on assets, specifications, assignments, team members, returns, repairs, attachments, asset types, vendors, employees, software products/subscriptions/allocations, inspections, tickets and settings is captured automatically (SQLAlchemy session hook) and grouped into **one record per action per asset** with old → new values, actor from the sign-in token, source (web / system / tasqberry / legacy), reason, reference and file ids.
- Append-only in the database (triggers). No API route edits or deletes a record.
- Reasons are required for: edits that change purchase cost/date or warranty or make the condition worse, deleting an asset, marking an asset found; lost and dump already required one.
- A refused action writes no audit record (the whole transaction rolls back).
- Fixed this session: records made by the TasQBerry webhook were labelled `system`; the source is now captured when the action happens.
- Screens: Audit log page (filters, IST times, Excel export), asset History → Audit trail. Module `audit` is read-only by design.
- Organisation: single company today; audit rows carry user id/name/email. An `organization_id` was not added to `audit_log` (rows inherit organisation from the asset/user when SaaS tenancy is introduced).

## Item 4 — AI expense monitoring

- Software products with category **AI** (also "AI tools", "Artificial Intelligence", "GenAI") feed the dashboard: monthly/yearly spend per currency, active tools, added this month, seats bought/used/unused, possible saving, spend by tool and by cost-owner department, 12-month trend from the stored cost history, renewals in 30 days, Excel export with five sheets.
- Totals for five sample tools match a hand calculation (test).
- Module `ai_spend` can only be granted Read; presets "Accounts – view only" and "Marketing – view only" give AI spend + Software read. A full write-route sweep confirms a read-only user is refused everywhere (`test_read_only_sweep.py`).

## Item 5 — Photo proof of condition

- Shared file store (PostgreSQL today, one module to change for cloud storage): photos resized to 1600 px, thumbnails, EXIF stripped, SHA-256 checksum, verify endpoint. HEIC accepted only if `pillow-heif` is installed (it is not; users get a clear message).
- Condition check per stage with checklist, overall condition, notes, server time and user. Required by default for returns and repair dispatch; the server refuses the action without a valid, unused check for that asset and stage.
- Inspections and inspection photos cannot be edited or deleted (triggers).
- Screens: condition-check dialog with phone-camera slots on Returns, Repairs and the asset page; inspection list with before/after comparison; rules panel in Settings → Asset policies.

## Item 3 — Vendor emails

- Templates (repair request, repair reminder, quotation request, purchase order, delivery follow-up, internal approval and failure notices) with placeholders; reference numbers `AM-REP-`, `AM-PUR-`, `AM-APR-`.
- Outbox with 3 attempts and back-off, failure alert to the IT admin, 2 reminders then escalation, "vendor replied" to stop reminders, recipients limited to the vendor's own addresses (CC also company addresses).
- SMTP password only in `.env`; SMTP settings page with test email. Background jobs run only where startup maintenance is allowed (never from a development PC pointed at the company database — unit-tested).
- Duplicate sending: each outbox row is sent once; a retry is explicit; the job locks rows (`FOR UPDATE SKIP LOCKED`).

## Item 9 — Approval workflow

Rewritten on 1 December 2026; the earlier built-in chains, amount ranges, department teams, backups and escalation were removed. See [`APPROVAL_WORKFLOW_GUIDE.md`](APPROVAL_WORKFLOW_GUIDE.md).

- Tables `approval_rules`, `approval_requests`, `approval_steps`, `approval_quotations`, and the unused `company_holidays` (migrations `b6e2d8f4a7c1`, `c3e5a7b9d1f4`, `d4f6a8c0e2b5`).
- Request types: procurement, disposal, other. A replacement needs no approval (a new item is bought with a separate Procurement request). One active chain per type; each stage names its approvers. Nothing is built in: a request cannot be sent until an Admin saves the chain (`409`, with the setting to open).
- First response wins, per stage: every named approver can act the moment the stage opens; the first approve, reject or send back closes it and is recorded; others are told who acted (`409`). Decisions are serialised by a row lock, tested with simultaneous requests.
- Reject needs a reason, send back needs correction instructions. A requester does not decide their own request unless an Admin allows it. Approved requests are locked. Duplicate decisions and submissions are refused.
- Purchase flow: IT raises, collects and recommends a vendor quotation, sends for approval (Operations then Accounts for this company), IT Admin department users place the order with a PO number (email to the chosen vendor only), then completes it.
- Deadlines count working days (Monday to Friday, IST); there are no company holidays. A late stage tells the requester once; the requester can resend; an Admin can add an approver (audited, with reason).
- Notifications are queued and sent by the background job, each with the request reference and a link (`APP_BASE_URL`). Retries and failures are logged.
- Screens: Approvals (Waiting for me with count badge, My requests, All requests), request form, request page (stages, who decided, activity list, resend, add an approver, quotations and order), Settings > Approval rules (approvers per stage, three options, recent changes).
- Tests: 27 backend tests in `test_approval_policy.py`, 3 in `test_holiday_migration.py` (the unused table), plus `test_approvals.py` (19) and `test_quotation_flow.py` (5); frontend tests for the request page, rules panel and quotations.

## Item 1 — TasQBerry integration

See `TASQBERRY_INTEGRATION_GUIDE.md`. Built: reusable integration layer (HMAC-signed requests with replay window, event log, idempotent inbound events, outbound delivery with retries, held updates, hourly release), TasQBerry connector using TasQBerry's real statuses and severities, asset tickets with asset matching, admin screen (status, settings, test connection, sync history, retry). **Dependency:** the TasQBerry team must add the webhook and the status endpoint.

## Item 6 — Invoice PDF to asset

See `INVOICE_IMPORT_GUIDE.md`. Built: upload, text extraction (`pypdf`), optional OCR and optional internal AI provider, rule-based field mapping, one row per unit, validation (duplicates, serials, totals, dates, vendor), review screen with the PDF beside the fields, approve (assets created in one transaction, once) or reject, vendor requirement form PDF. **Dependencies:** sample real invoices to measure accuracy; management decision on an AI provider; OCR install for scanned invoices.

## Item 7 — Market benchmarking

`MARKET_BENCHMARKING.md`: comparison with Snipe-IT, ManageEngine AssetExplorer, Freshservice and Asset Panda across 26 areas, gaps, strengths and a prioritised roadmap (2FA/SSO and QR scanning first).

## Database changes

Seven additive revisions `d1a7e3c5b9f2` → `e1b5c9d3f7a2`; details in `DATABASE_MIGRATION_GUIDE.md`.

## New frontend screens

Audit log; AI spend; Approvals and approval detail; Tickets and ticket detail; Invoice import and invoice review; Settings → Approval rules / Asset policies / Email / Integrations (approval rules and settings, condition-check rules, email SMTP/templates/outbox, TasQBerry integration). Additions to existing screens: asset page (audit trail view, condition checks, request disposal, reason prompts), asset form (reason for sensitive edits), Assets list (delete reason), Returns and Repairs (condition checks, email vendor, email history), Vendors (email fields, email vendors), vendor page (email history), Software form (AI category, cost owner department, onboarded date), Users (view-only presets).

## New API endpoints (75)

| Area | Method | Path |
|---|---|---|
| AI spend | GET | `/api/ai-spend/summary`, `/by-tool`, `/by-department`, `/trend`, `/renewals`, `/export` |
| Audit | GET | `/api/assets/{asset_id}/history`, `/api/audit-logs`, `/api/audit-logs/facets`, `/api/audit-logs/export` |
| Inspections and files | GET | `/api/inspections/template`, `/api/inspections/{id}`, `/api/assets/{id}/inspections`, `/api/files/{id}`, `/api/files/{id}/verify`, `/api/settings/inspection-rules` |
| | POST/PUT | `/api/inspections`, `/api/settings/inspection-rules` |
| Email | GET | `/api/repairs/{id}/email-draft`, `/api/repairs/{id}/emails`, `/api/vendors/{id}/emails`, `/api/email/outbox`, `/api/email/templates`, `/api/settings/smtp` |
| | POST/PUT | `/api/repairs/{id}/email`, `/api/email/compose`, `/api/email/outbox/{id}/retry`, `/cancel`, `/replied`, `/api/email/templates/{code}` (PUT), `/api/email/templates/{code}/reset`, `/api/settings/smtp` (PUT), `/api/settings/smtp/test` |
| Approvals | GET | `/api/approvals`, `/mine`, `/waiting`, `/waiting/count`, `/rules`, `/approvers`, `/{id}`, `/{id}/documents/{file_id}`, `/api/settings/approvals` |
| | POST/PUT | `/api/approvals`, `/{id}` (PUT), `/{id}/submit`, `/approve`, `/reject`, `/send-back`, `/cancel`, `/complete`, `/quotation`, `/documents`, `/api/approvals/rules` (PUT), `/api/settings/approvals` (PUT) |
| Tickets and integration | GET | `/api/tickets`, `/api/tickets/{id}`, `/api/integrations/events`, `/api/integrations/tasqberry/settings` |
| | POST/PUT | `/api/tickets`, `/{id}/status`, `/{id}/match`, `/{id}/link-repair`, `/{id}/comments`, `/api/integrations/tasqberry/events` (signed webhook, no sign-in), `/api/integrations/tasqberry/test`, `/api/integrations/tasqberry/settings` (PUT), `/api/integrations/events/{id}/retry` |
| Invoices | GET | `/api/invoice-imports`, `/{id}`, `/{id}/file`, `/requirement-form` |
| | POST/PUT | `/api/invoice-imports` (upload), `/{id}` (PUT review), `/{id}/approve`, `/{id}/reject` |

## Configuration

`backend/.env`: `SMTP_PASSWORD` (and SMTP host/user/from), `TASQBERRY_WEBHOOK_SECRET`, `TASQBERRY_API_TOKEN`, `INVOICE_AI_PROVIDER` (`none`), `INVOICE_AI_URL`. New module permissions: `audit` (read only), `ai_spend` (read only), `approvals`, `tickets`, `invoices`. New Python dependency: `pypdf==5.1.0`.

## External dependencies and decisions still open

1. Approval chains, amounts and approvers (management / Finance).
2. SMTP account and sender address (IT / Admin).
3. Checklist and photo counts per stage (IT).
4. TasQBerry webhook + status endpoint + test environment (TasQBerry team).
5. AI provider choice for invoices and ~20 sample invoices (management, IT security, procurement).
6. Names of Accounts and Marketing view-only users.
