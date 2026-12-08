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
| 6 Invoice PDF to asset | **Completed in development (approved 7 Dec 2026)**: rule-based reader, AI provider slot off | Yes (generated PDFs; 298 focused backend, 105 frontend) | Yes (Bill Autofill, import, registration and linking on a scratch database, 7 Dec) | Not on real vendor invoices yet | No |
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

### Failed email alerts (item 3, 2 December 2026)

When a vendor email fails for good (3 attempts: now, +2 min, +10 min), the person who sent it, and no one else, gets one email: subject `Purchase Order Email Failed` (or `Quotation Request`, `Repair Request`, `Delivery Follow-up`, `Vendor Reminder` for those emails) with the reference, vendor, the address tried, the time (IST), the reason with anything credential-like removed, and what to do. The sender is the account saved on the email (`email_outbox.created_by_user_id`, filled from the signed-in user, never from a request) and its address is read from that account when the alert is made. A temporary failure that succeeds on retry sends nothing. An alert is made once per failure (`failure_alerted_at`); a manual Retry that fails again is reported once more. If the sender has no valid address, is inactive or was deleted, the audit trail records `EMAIL_FAILURE_ALERT_NOT_SENT` with the reason and nobody else is told. A failed alert is recorded as `EMAIL_FAILURE_ALERT_UNDELIVERED` and never alerts again. Alerts are visible only to Admins. The IT admin email setting is now used only for vendor no-reply escalations. Approval notices and other system emails have no sender, so a failure is only logged. Needs migration `e6b8c0d2f4a7` (two columns on `email_outbox`). Tests: `test_email_failure_alerts.py` (12), `test_email_initiator_migration.py` (3), one in `test_quotation_flow.py` and one rewritten in `test_vendor_emails.py`.

## Item 4 — AI expense monitoring

- Software products with category **AI** (also "AI tools", "Artificial Intelligence", "GenAI") feed the dashboard: monthly/yearly spend per currency, active tools, added this month, seats bought/used/unused, possible saving, spend by tool and by cost-owner department, 12-month trend from the stored cost history, renewals in 30 days, Excel export (nine sheets, see the final rules below).
- Totals for five sample tools match a hand calculation (test).

### Final rules (task 4, 2 December 2026)

The owner accepted all 13 proposals; decision 12 is option A (IT Admin and Operations enter usage, Accounts is read-only).

- **Three measures, never mixed (reviewed 3 December 2026).** *Monthly contracted* is the fixed recurring cost of plans that are Active or Renewing (monthly = period cost ÷ months in the billing cycle; yearly = monthly × 12). *Actual usage this month* is what usage-based plans were recorded as billed for the current month. *One-time AI charges this month* are one-time purchases dated this month. Each has its own card, its own chart view and its own Excel row, and none is folded into another. A *Combined total this month* is still shown for reference, named for what it is: the plain sum of those three, labelled "not actual spend" with its calculation written out (API field `combined_this_month`). Nothing that adds a contracted commitment to real charges is called "actual".
- **Usage and API plans** (billing cycle Usage, or license model Usage / Consumption) have their own card. The figure is what was recorded as billed for the month. A usage plan with nothing recorded yet shows its monthly budget as "budgeted, not reported yet" and the budget is never added to the actual figure. A product with a seat fee and usage is two plans under one product; a usage plan carries no seats or unit price. A usage plan that also has a fixed period cost still counts that fixed amount as contracted.
- **One-time AI charges** (billing cycle One-time, or a perpetual license) are listed on their own, for this month and this year. The charge date is the plan's start date; it counts once the plan has started and is not a Trial or Pending plan.
- **Which plans count.** Only Active and Renewing plans are in the contracted totals. Trial, Pending and Suspended plans are listed under "Not counted yet" with the reason. Cancelled, expired and archived plans stay in the monthly trend for every month before they ended (cancellation effective date; renewal date for an expired plan; otherwise the date the history recorded the status change or the archiving). Usage that was recorded counts whatever the plan's status.
- **Currency.** INR is the main figure. Every other currency has its own figure. Nothing is converted.
- **Cost owner.** One department per plan (`cost_owner_department`, else the product's department, else Unassigned).
- **AI.** A product is AI when its category is one of: AI, AI tools, AI tool, Artificial Intelligence, Generative AI, GenAI, Gen AI (trimmed, any case).
- **Monthly usage ledger.** New table `software_usage_entries`: one entry per usage plan per month (amount, currency, note, who recorded it, when). Saving the same month again corrects it; an entry can be removed. Every record, correction and removal is written to the software history and the audit trail (`UPDATED`, with the entry as details). Refused: a plan that is not usage-based, an archived plan or product, a future month, a month before the plan started, a negative amount, a currency different from the plan's, a note that looks like a secret. A cancelled or expired plan can still take its final bills; the month the plan started in is allowed. The plan's currency cannot be changed while it has usage entries (they are kept in the currency they were billed in and never converted): remove the entries or add a new plan in the other currency. For the current month the plan's "Actual usage" on the Software page is kept equal to the entry.
- **Who can enter usage.** IT Admin and Operations (write access to the Software module). No usage-specific permission was added: `PUT` and `DELETE` use the same check as every other Software write route. The Admin role passes it because the Admin role already has write access to every module in this application (`can_write` in `core/access.py`), not because of a usage grant, and it is not the IT Admin department. A department only seeds a user's saved permissions: an Accounts, HR or no-department user has no usage write unless an Admin gave them Software write. Accounts and anyone else with Software read see the entries, read-only (`PUT` and `DELETE` need Software write). Screen: Software → the plan → Monthly usage. AI spend links to it (`/software/ID?subscription=PLAN`).
- **Alerts on screen** ("Needs attention"): renewal within 30 days (warning when 7 days or less), a new AI tool in the last 30 days, unused seats (half the seats or more unused, with a saving), budget exceeded (critical), usage not recorded for last month (info). No email alerts yet.
- **Not built, as decided.** No link between a usage entry and an invoice. The two tabs under Software (Subscriptions, AI spend) stay.
- **Endpoints.** `GET /api/ai-spend/usage`, `/one-time`, `/not-counted`, `/alerts` (module `ai_spend`, read); `GET /api/software/subscriptions/{id}/usage`, `PUT` and `DELETE /api/software/subscriptions/{id}/usage/{YYYY-MM}`. The Excel export has nine sheets: Summary, By tool, By department, Renewals (30 days), Monthly trend, Usage and API, One-time charges, Not counted yet, Alerts.
- **Migration.** `f7a3c1e9b5d2` (one new table). Rehearsed on a local scratch database only; **not applied to the company database** (still at `d4f6a8c0e2b5`, so `e6b8c0d2f4a7` and `f7a3c1e9b5d2` both wait). The downgrade refuses while the table holds rows.
- **Tests.** `test_ai_spend.py`, `test_ai_spend_usage.py` (10), `test_usage_migration.py` (5); frontend `AiSpend.test.tsx` (10), `SoftwareUsagePanel.test.tsx` (6) and five new cases in `SoftwareDetail.test.tsx`.
- Module `ai_spend` can only be granted Read; presets "Accounts – view only" and "Marketing – view only" give AI spend + Software read. A full write-route sweep confirms a read-only user is refused everywhere (`test_read_only_sweep.py`).

## Item 5 — Photo proof of condition

- Shared file store (PostgreSQL today, one module to change for cloud storage): photos resized to 1600 px, thumbnails, EXIF stripped, SHA-256 checksum, verify endpoint. HEIC accepted only if `pillow-heif` is installed (it is not; users get a clear message).
- Condition check per stage with checklist, overall condition, notes, server time and user. Required by default for returns and repair dispatch; the server refuses the action without a valid, unused check for that asset and stage.
- Inspections and inspection photos cannot be edited or deleted (triggers).
- Screens: condition-check dialog with phone-camera slots on Returns, Repairs and the asset page; inspection list with before/after comparison; rules panel in Settings → Asset policies.

### Photo evidence is IT Admin only, with a recorded override (task 5, 2 December 2026)

- **Who.** Taking a condition check, seeing one, opening its photos, attaching one to a step and overriding the rule are for **active users of the IT Admin department** only. The server reads the department from the saved account (`is_it_admin`, the same rule that lets only IT Admin place orders). The Admin role alone is not enough and nothing the browser sends (fields, headers, query, token claims) is looked at. Everyone else gets 403 on the check, list, comparison and file endpoints, and does not see the photo section in the forms.
- **Steps that need photos (decision confirmed: IT Admin handles every photo-required step).** The rules are unchanged (return and repair dispatch need photos by default; issue, repair received and disposal when an Admin switches them on). Anyone who is not an IT Admin cannot finish a step that needs photos: they get "This step needs photo evidence, and only an IT Admin can provide it" and an IT Admin completes it. Steps that need no photos are untouched.
- **Override.** An IT Admin who genuinely cannot provide the photos ticks "I cannot provide the photos (override)" and gives a reason (required; blank or spaces are refused, at most 500 characters). The step goes ahead without photos. It is only possible where the rule requires photos, and not together with a check.
- **Record.** Every override writes its own audit row, `PHOTO_OVERRIDE`, that shows on the asset's Audit trail: the IT Admin's user id, name and email (from the sign-in), the asset, the stage, the reason, the related return or repair, and the server time. The audit table cannot be edited or deleted. No check and no photo is created, so an overridden step never looks as if it has photographs.
- **Rules (decision 3 Dec 2026: the Admin role or the IT Admin department).** Changing the photo rules (Settings → Asset policies, `PUT /api/settings/inspection-rules`) is for an active account with the **Admin role** or in the **IT Admin department** (`can_manage_photo_rules`); anyone else, and every inactive account, gets 403 "Only an Admin or an IT Admin can change the photo rules." This is configuration only: the Admin role still gets no photo-evidence access (no upload, view, verify, override or finishing a photo-required step; those stay IT Admin only). An IT Admin who is not an Admin sees a Settings page with Profile and Asset policies only. The rules can still be read by anyone signed in, and the screen is read only for them. Validation, the saved format and the audit entry (`SETTINGS_CHANGED`) are unchanged. The route and `inspections.save_rules` both check it, and no other code writes this setting.
- **Vendor repair email.** Listing a repair's condition photos in the email draft, and attaching them to the vendor email, is IT Admin only (403 for anyone else who tries to attach them). Other users with repairs access can still send the email, without photos.
- **An Admin cannot change their own department (decision 2 Dec 2026).** The department decides who may order and handle photo evidence, so an Admin cannot move themselves in or out of IT Admin; another Admin makes the change. `PUT /api/users/{id}` on your own account with a different department returns 400 "You cannot change your own department. Ask another Admin to do it." (saving the unchanged department is accepted). The Settings screen sends no changes for your own account and says so. When another Admin changes someone's department the audit trail records `USER_UPDATED` with the old and new department.
- No database migration.

## Item 3 — Vendor emails

- Templates (repair request, repair reminder, quotation request, purchase order, delivery follow-up, internal approval and failure notices) with placeholders; reference numbers `AM-REP-`, `AM-PUR-`, `AM-APR-`.
- Outbox with 3 attempts and back-off, failure alert to the person who sent the email and nobody else (see "Failed email alerts" below), 2 reminders then escalation to the IT admin address, "vendor replied" to stop reminders, recipients limited to the vendor's own addresses (CC also company addresses).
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

See `INVOICE_IMPORT_GUIDE.md`. Built: upload, layout-aware text extraction from digital PDFs (`pypdfium2`, `pypdf` fallback), OCR for scanned invoices (RapidOCR, in memory, per-field scores), rule-based field mapping, one row per unit, validation (duplicates, serials, dates, vendor) plus the invoice's own arithmetic (quantity x rate, lines vs taxable value, CGST/SGST/IGST vs tax total, taxable + tax vs invoice total: flagged, never corrected), manual-review marks for uncertain OCR, review screen with the PDF beside the fields, approve (assets created in one transaction, once) or reject, vendor requirement form PDF. Optional internal AI provider (`INVOICE_AI_PROVIDER=local_http`); **none by default**, the rule-based path works alone.

- **Task 6 (3 Dec 2026).** Verified with ten synthetic invoices (`backend/tests/fixtures/invoices/`, including a clean and a degraded scan through the real OCR) end to end, API and browser. New columns `due_date`, `cgst`, `sgst`, `igst` on `invoice_imports` (migration `a9d4b7e1c3f5`, **not applied to the company database**). The multi-unit upload button now shows for everyone with Invoices write access (it was hidden from people who could also add assets). Tests: `test_invoice_fields.py`, `test_invoice_checks.py`, `test_invoice_corpus.py`, `test_invoice_tax_migration.py`; frontend `InvoiceReview.test.tsx`, `InvoiceImports.test.tsx`.
- **Asset type mapping (4 Dec 2026).** The reader's kind (`KEYBOARD`) is now resolved against the company's own asset type codes (`KEYBD`) by code, a known alternative code, or a unique name, in `invoice_asset_types.py`; accessories and sets get no kind. The single-asset bill autofill uses the same lookup. Tests: `test_invoice_asset_types.py`, and the asset type section of `test_invoice_corpus.py` (which now uses the seeded master list).
- **Acceptance check (7 Dec 2026).** Validation rules are unchanged (the five extra proposals were declined). Three defects in the original behaviour were fixed: the warranty written under an item was not read on most multi-item digital invoices, the bill autofill used the bill's first serial number whatever line it chose, and it filled an unclassified line without saying it was a guess. Each item now carries its own warranty and serials (`invoice_lines.py`, `ExtractedLine.serials`), and the autofill adds a note when it guesses a line. Tests: `test_invoice_item_details.py` and the new corpus tests.
- **Status: COMPLETED IN DEVELOPMENT (approved 7 Dec 2026).** Focused results at approval: backend 298 passed, frontend 105 passed, TypeScript clean, no lint errors in changed files, production build succeeded, browser check passed on a scratch database (Laptop and Keyboard Bill Autofill, an 8-unit invoice registered and linked, an unknown product picked by hand, manual corrections kept after reopening). Not committed, not deployed.
- **Declined, not built (7 Dec 2026):** due date against invoice date, new zero or missing total rules, vendor GSTIN comparison, an active asset type check at approval, blocking on arithmetic mismatches with an IT Admin override, and an override audit workflow. The validation rules stay as they are; mismatches remain warnings.
- **Future enhancements (recorded only; none approved or built):** C1 show invoice number, PO and quantity on Add asset; C2 fill nothing from a line of another recognised kind; C3 record cost net of discount; C4 a currency note on the single-asset bill autofill; C5 better brand and model reading, more product kinds, more vendor layouts, faster OCR; C6 per-item serials when the multi-unit import creates assets.
- **Dependencies:** about 20 real invoices to measure accuracy on real layouts; management decision on an AI provider (none is needed for the rule-based path); migration `a9d4b7e1c3f5` still has to be applied to the company database.

## Item 7 — Market benchmarking

`MARKET_BENCHMARKING.md`: comparison with Snipe-IT, ManageEngine AssetExplorer, Freshservice and Asset Panda across 26 areas, gaps, strengths and a prioritised roadmap (2FA/SSO and QR scanning first).

## Database changes

Seven additive revisions `d1a7e3c5b9f2` → `e1b5c9d3f7a2`; details in `DATABASE_MIGRATION_GUIDE.md`.

## New frontend screens

Audit log; AI spend; Approvals and approval detail; Tickets and ticket detail; Invoice import and invoice review; Settings → Approval rules / Asset policies / Email / Integrations (approval rules and settings, condition-check rules, email SMTP/templates/outbox, TasQBerry integration). Additions to existing screens: asset page (audit trail view, condition checks, request disposal, reason prompts), asset form (reason for sensitive edits), Assets list (delete reason), Returns and Repairs (condition checks, email vendor, email history), Vendors (email fields, email vendors), vendor page (email history), Software form (AI category, cost owner department, onboarded date), Users (view-only presets).

## New API endpoints (75)

| Area | Method | Path |
|---|---|---|
| AI spend | GET | `/api/ai-spend/summary`, `/by-tool`, `/by-department`, `/trend`, `/renewals`, `/usage`, `/one-time`, `/not-counted`, `/alerts`, `/export` |
| Software usage | GET, PUT, DELETE | `/api/software/subscriptions/{id}/usage`, `/usage/{YYYY-MM}` |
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
