# Market benchmarking and gap assessment (plan item 7, round 3)

> **INTERNAL COMPANY DOCUMENTATION.** For management and the product team only. Do not publish it, send it outside the company or expose it through the application (it has no screen, route or sidebar entry). This is a research document, not an application module: it does not approve, schedule or start any development.

**Research as of 8 December 2026.** Compared products: Snipe-IT, ManageEngine AssetExplorer, Freshservice ITAM, Asset Panda. Earlier versions: 26 November 2026 (round 2).

## 1. How to read this

- **Our application** was checked against the code and project documentation in this repository (branch `Radheshyam`, development), not against plans. The labels in the "Our application" column describe what the code provides. They say nothing about what runs in production; see section 2.
- **Competitors** were checked against official vendor documentation, product pages, pricing pages and release notes only (sources in section 7). No trial accounts were created, no paid plans were used and no vendor was contacted. A vendor statement is a claim by the vendor, not an independent test.
- **Every row of the evidence log (section 5) records** the competitor, the feature, the label, the source link, the date checked (all 8 December 2026) and a short explanation or limitation. Where a source page has its own date, the explanation says so.
- **Editions and plans matter.** Freshservice puts contracts, purchase orders, software asset management and SaaS discovery in the Pro plan and above. AssetExplorer Cloud and On-premises differ. A label means "described as available in at least the edition named in the evidence".

### The four labels (used for every cell in this report)

| Label | Meaning |
|---|---|
| **Fully available** | An official source describes the capability as available. |
| **Partially available** | An official source shows only part of the capability, only some editions, a beta or planned part, or states a limitation. |
| **Not available** | An official source states the capability is not provided. Not finding a mention is **not** enough for this label. |
| **Requires verification** | The official sources reviewed do not give enough evidence either way, conflict, or could not be read. |

### Status words for our own application (section 2 only)

**Implemented and tested in development**, **Deployed and verified in production**, **Not implemented**, **Requires verification**.

## 2. Development versus production status of our application

### 2.1 What the project documents say about production

- **No feature of this repository is recorded as deployed to production.** `IMPLEMENTATION_STATUS.md` shows "Deployed to production: No" for every implemented plan item (item 7, this report, and item 2, on hold, have no deployment entry).
- The company VM was last recorded as running older code ("must be updated before its next restart", 26 November 2026).
- The company database is recorded at revision **`d4f6a8c0e2b5`** (migrated 1 December 2026; `APPROVAL_WORKFLOW_GUIDE.md`, `IMPLEMENTATION_STATUS.md`). **This was taken from those documents only and has not been independently re-verified.** The company database was not queried or touched for this refresh.
- The code's current head revision is `a9d4b7e1c3f5`. Production startup refuses to run unless the database revision equals the head shipped with the code (`PRODUCTION_DEPLOYMENT_GUIDE.md`), so the new code cannot start in production until the migrations below are applied.
- Tasks 3, 4, 5, 6 and 9 are in `e3b6063` on branch `Radheshyam` (commits `e23a3f7`, `4c1feab`, `70a7f73`; pull requests #35 and #36). This report and the Task 8 audit-trail completion are in `44308fb` (11 December 2026). The earlier wording "all work is uncommitted" no longer applies. Being committed is not the same as being deployed. The local `origin/production` ref was still `e3b6063` and was not re-fetched.

### 2.2 Known pending migrations (not applied to the company database)

| Revision | Task | What it adds | Status |
|---|---|---|---|
| `e6b8c0d2f4a7` | Task 3: failed-email alerts | Two columns on `email_outbox` (who sent it, once-only failure alert) | Not applied per project documentation; not re-verified |
| `f7a3c1e9b5d2` | Task 4: AI spend | Table `software_usage_entries` (monthly billed usage) | Not applied per project documentation; not re-verified |
| `a9d4b7e1c3f5` | Task 6: invoice import | Due date, CGST, SGST and IGST on `invoice_imports` | Not applied per project documentation; not re-verified |

Apply order, if `alembic current` still shows the previously recorded revision: `d4f6a8c0e2b5` (recorded 1 December 2026, not re-verified) → `e6b8c0d2f4a7` → `f7a3c1e9b5d2` → `a9d4b7e1c3f5` (code head).

### 2.3 Feature status

| Feature | Status | Production note |
|---|---|---|
| Core hardware assets, assignment, returns, repairs, vendors | Implemented and tested in development | An older version runs on the VM. Whether it matches this code: **Requires verification** |
| Audit trail (item 8) | Implemented and tested in development | Recorded as not deployed |
| AI spend dashboard (item 4) | Implemented and tested in development | Needs `f7a3c1e9b5d2`; recorded as not deployed |
| Photo evidence of condition (item 5): IT Admin department only, rules configurable by an Admin or IT Admin, override with a recorded reason | Implemented and tested in development | Recorded as not deployed. A real photo upload could not be tried in the test browser |
| Vendor emails by SMTP and failure alerts (item 3) | Implemented and tested in development | Tested with a mock mail server; **no real email has been sent** (real delivery: Requires verification). Needs `e6b8c0d2f4a7`; recorded as not deployed |
| Approval workflow (item 9) | Implemented and tested in development | Recorded as not deployed. The `company_holidays` table on the company database is unused |
| Procurement flow: request → quotations → approval → order placed | Implemented and tested in development | Part of item 9; recorded as not deployed |
| Invoice PDF import, Bill Autofill and scanned-invoice reading (item 6) | Implemented and tested in development (approved 7 December 2026) | Not tried on real vendor invoices. Needs `a9d4b7e1c3f5`; recorded as not deployed |
| TasQBerry connector (item 1) | Implemented and tested in development (our side only) | TasQBerry has no webhook or status API yet, so it has not been verified against the real system: Requires verification |
| Asset location tracking (item 2) | Not implemented (on hold) | Only a location field kept in step with the holder exists |
| QR / barcode labels and scanning | Not implemented | |
| Two-factor authentication and SSO | Not implemented | |
| Asset discovery, CMDB | Not implemented | |
| Public API keys and outbound webhooks | Not implemented | |
| Scheduled and custom reports | Not implemented | |
| In-app, Slack or Teams notifications | Not implemented | |
| Native or offline mobile app | Not implemented | |
| Purchase-order record, goods-receipt record | Not implemented | The approval request carries an order reference, order vendor and "ordered by"; see row 6 |
| Tenant isolation, billing, self-signup | Not implemented | `organization_id` exists on only 5 of 39 tables |
| **Deployed and verified in production** | Nothing recorded | No evidence for any feature in this repository |

## 3. Feature comparison (26 areas)

"Our application" shows what the code provides in development. Competitor cells show the label only; the source and limitation for each cell are in section 5. Detail on our own statuses is in section 2.

| # | Area | Our application | Snipe-IT | ManageEngine AssetExplorer | Freshservice ITAM | Asset Panda |
|---|---|---|---|---|---|---|
| 1 | Hardware asset management | **Fully available**: asset types (useful life), specifications, warranty dates, attachments, daily health check | Fully available | Fully available | Fully available | Fully available |
| 2 | Software asset management | **Fully available**: products, subscriptions, seats, allocations, renewals, cost history, usage-based billing entries | Partially available | Fully available | Fully available | Partially available |
| 3 | Software licence compliance | **Partially available**: seat limit enforced, unused seats shown; no installed-software scanning | Partially available | Fully available | Fully available | Partially available |
| 4 | AI application expense tracking | **Fully available**: dedicated AI spend dashboard (by tool and department, 12-month trend, unused-seat saving, Excel export, view-only roles) | Requires verification | Requires verification | Partially available | Requires verification |
| 5 | Asset lifecycle | **Fully available**: purchase → assign → return → repair → lost/found → dump, with an append-only timeline | Fully available | Fully available | Fully available | Fully available |
| 6 | Procurement | **Partially available**: approval request → vendor quotations → chosen quotation approved → order placed, with order reference, order vendor and "ordered by" kept on the request. No separate PO record, no goods-receipt record, and the invoice import is not linked to the request or its order reference | Requires verification | Fully available | Fully available | Partially available |
| 7 | Asset assignment | **Fully available**: employees and teams, accessories noted at assignment | Fully available | Fully available | Fully available | Fully available |
| 8 | Returns | **Fully available**: return flow with condition check. Photo evidence is for the IT Admin department only (an Admin role alone does not pass); the rule is set by an Admin or IT Admin, and an override is recorded with its reason | Fully available | Partially available | Requires verification | Fully available |
| 9 | Repair management | **Fully available**: repair records with cost, vendor email thread and reminders | Partially available | Requires verification | Partially available | Fully available |
| 10 | Vendor management | **Fully available**: vendors with repair and sales contacts, email history | Partially available | Fully available | Fully available | Partially available |
| 11 | Approval workflows | **Partially available**: by design, named approvers per stage, the same chain whatever the amount, **first response wins**; no amount tiers, no backups, no escalation. A late stage emails the requester, who can resend. A requester cannot act on their own request unless the setting is turned on. Disposal needs approval **only if the setting is on (default off)** | Partially available | Fully available | Fully available | Partially available |
| 12 | Audit trail | **Fully available**: automatic capture of who, when, old → new value and reason; append-only in the database; Excel export | Fully available | Fully available | Fully available | Fully available |
| 13 | QR / barcode | **Not available** | Fully available | Fully available | Partially available | Fully available |
| 14 | Mobile support | **Partially available**: responsive web; the condition-photo field is a standard image file input (no dedicated camera control; a phone browser may offer its camera); no native or offline app | Partially available | Fully available | Fully available | Fully available |
| 15 | Asset discovery | **Not available** | Not available | Fully available | Fully available | Requires verification |
| 16 | Location tracking | **Partially available**: location field kept in step with the holder; live tracking on hold (item 2) | Partially available | Partially available | Partially available | Partially available |
| 17 | CMDB | **Not available** | Requires verification | Fully available | Fully available | Requires verification |
| 18 | Integrations | **Partially available**: SMTP email; TasQBerry connector (our side only, not verified against the real system) | Fully available | Fully available | Fully available | Fully available |
| 19 | API and webhooks | **Partially available**: internal REST API (JWT sign-in) used by the application; signed inbound webhook for TasQBerry; no API keys, no outbound webhooks | Fully available | Fully available | Fully available | Fully available |
| 20 | Notifications | **Partially available**: email only (vendors, approvals, failure alerts); no in-app, Slack or Teams | Fully available | Fully available | Requires verification | Fully available |
| 21 | Reporting | **Partially available**: six operational reports (filters apply to downloads), AI spend report, audit export; no custom or scheduled reports | Partially available | Fully available | Fully available | Fully available |
| 22 | Security | **Partially available**: sign-in rate limiting after repeated failures (blocked attempts are audited), idle timeout, session revocation, server-side permission checks, password-reset code; **no 2FA, no SSO** | Fully available | Fully available | Fully available | Partially available |
| 23 | User roles | **Fully available**: per-module none/read/write, department rules (for example the IT Admin department for photo evidence), view-only presets | Fully available | Fully available | Fully available | Fully available |
| 24 | Automation | **Partially available**: daily health job, email retries and vendor reminders, approval late notices; no rules engine | Partially available | Fully available | Fully available | Fully available |
| 25 | AI capabilities | **Partially available**: rule-based invoice reading plus RapidOCR for scanned invoices; an AI provider slot exists and is off; no AI assistant | Partially available | Requires verification | Partially available | Fully available |
| 26 | SaaS readiness | **Partially available**: `organization_id` on 5 of 39 tables (`approval_rules`, `approval_requests`, `asset_tickets`, `integration_events`, `invoice_imports`), nullable, not enforced; no tenant isolation, billing or self-signup | Fully available | Fully available | Fully available | Fully available |

Counts of "Requires verification" cells: Snipe-IT 3, ManageEngine 3, Freshservice 2, Asset Panda 3 (listed in section 8).

## 4. Opportunities

These are research observations. None of them is an approved task.

### 4.1 What competitors offer that we lack

1. **QR / barcode labels and scanning**: Fully available at Snipe-IT, ManageEngine and Asset Panda; Partially available at Freshservice (scanning documented, label generation not). It is also the cheapest route to the location tracking item 2 asked about, so it may depend on that paused task.
2. **Two-factor authentication and SSO**: documented at Snipe-IT (TOTP, SAML), ManageEngine (SAML; 2FA in release notes) and Freshservice (SSO on Pro and above, 2FA in the audit log). Asset Panda: not confirmed.
3. **Asset discovery** (agent or network scan): ManageEngine and Freshservice. Snipe-IT states it provides no discovery agent and relies on MDM/RMM sync adapters. Asset Panda announced "Auto Discovery" on 12 November 2026; its scope could not be read (Requires verification).
4. **Public API with keys and outbound webhooks**: documented at all four (Snipe-IT's outbound webhooks cover check-in and check-out events only).
5. **Native mobile app**: Asset Panda (with offline work), ManageEngine and Freshservice; Snipe-IT's official app is in beta.
6. **Scheduled and custom reports**: Asset Panda, ManageEngine and Freshservice (Analytics Pro). Snipe-IT: Partially available.
7. **Purchase-order record with approvals and received items**: ManageEngine (cloud notes mention received items) and Freshservice (purchase orders, receipts, inventory replenishment; Pro and above).

### 4.2 What we have but should improve

1. **Procurement**: the order reference, order vendor and "ordered by" exist on the approval request. Missing: a PO record of its own, a goods-receipt record, and a link between the order and the invoice import.
2. **Notifications**: add an in-app notification list and an optional Slack/Teams channel.
3. **Licence compliance**: compare allocations with what is actually installed (needs discovery or an MDM feed).
4. **TasQBerry integration**: finish and verify once TasQBerry exposes its webhook and status endpoint (see `TASQBERRY_INTEGRATION_GUIDE.md`).
5. **Invoice reading**: scanned invoices are already read by RapidOCR (item 6, in development). What remains is measuring accuracy on about 20 real vendor invoices and deciding whether an AI provider is wanted at all (the rule-based path needs none).

### 4.3 Where our application appears ahead

"Appears" because this rests on the sources reviewed; a competitor feature that its public pages do not describe would not show up here.

1. **AI spend monitoring** as a dedicated view-only dashboard for Accounts and Marketing. No source reviewed describes one at the other three; Freshservice's SaaS management is the nearest (Partially available). Absence from public pages is not proof of absence.
2. **Photo evidence of condition** with checksums and before/after comparison, restricted to the IT Admin department with a recorded override reason. No source reviewed describes this restriction. Asset Panda offers AI-assisted photo inspections, which is a different feature.
3. **Audit trail enforced by the database** (append-only triggers) with a reason recorded for sensitive edits. Competitors also have audit logs (for example Freshservice keeps its audit log 6 months); the difference is the database-level enforcement, which no source reviewed describes.
4. **Invoice-to-asset with human approval**, one asset per serial, duplicate invoice and serial checks, scanned-invoice reading (item 6, in development).

### 4.4 Features that could differentiate the product

1. "Asset passport": one shareable page per asset combining condition photos, repairs, costs, approvals and audit history (useful for resale, insurance and audits).
2. AI spend governance: alerts for new AI tools, unused seats and renewal price changes, sent to Accounts automatically.
3. Vendor scorecards from the data we already hold: repair turnaround, reply times, cost per repair.
4. A ticket-system connector framework (TasQBerry first, then others) using the same signed-webhook design.

### 4.5 Not needed for the immediate roadmap

- A complete CMDB with service-dependency mapping (an ITSM feature, not core to our users today).
- Continuous GPS or RFID tracking (the item 2 study recommends QR first; GPS only for vehicles or field kit).
- Telematics, fleet and facility-maintenance modules (Asset Panda's broader scope).

## 5. Competitor evidence log

All rows checked on **2026-12-08** from the official page linked in the row. The source key (S, M, F, A) is explained in section 7. "Not stated" means the pages reviewed do not say; it never means the vendor has confirmed absence.

### 5.1 Snipe-IT

| # | Feature | Label | Evidence | Checked | Explanation or limitation |
|---|---|---|---|---|---|
| 1 | Hardware asset management | Fully available | [S1](https://snipeitapp.com/product) | 2026-12-08 | Asset models, custom fields, statuses, assignment and physical location, full history |
| 2 | Software asset management | Partially available | [S1](https://snipeitapp.com/product), [S2](https://snipeitapp.com/faq) | 2026-12-08 | Licence records with seats and expiry alerts; no installed-software inventory described; FAQ says no discovery agent |
| 3 | Licence compliance | Partially available | [S1](https://snipeitapp.com/product), [S13](https://snipe-it.readme.io/reference/licenses) | 2026-12-08 | Seats and expiry only; no installed-versus-entitled check described |
| 4 | AI expense tracking | Requires verification | [S1](https://snipeitapp.com/product), [S12](https://snipe-it.readme.io/docs/mcp-server) | 2026-12-08 | No spend feature for AI tools described. The official MCP server lets external AI tools query Snipe-IT; it is not spend tracking. Absence is not an official statement |
| 5 | Asset lifecycle | Fully available | [S1](https://snipeitapp.com/product), [S11](https://snipe-it.readme.io/docs/depreciation-types) | 2026-12-08 | Deployable, pending, archived, lost/stolen states; checkout and checkin; maintenance history; depreciation types |
| 6 | Procurement | Requires verification | [S1](https://snipeitapp.com/product), [S8](https://snipe-it.readme.io/reference/api-overview), [S2](https://snipeitapp.com/faq) | 2026-12-08 | Supplier records exist; no purchase-order or approval workflow described. The FAQ line "We do not currently support purchase orders" is about payment methods for hosted subscriptions, so it is **not** used as evidence |
| 7 | Asset assignment | Fully available | [S1](https://snipeitapp.com/product) | 2026-12-08 | Checkout to users, kits, transfers between users, optional EULA acceptance and digital signature |
| 8 | Returns | Fully available | [S1](https://snipeitapp.com/product), [S4](https://snipe-it.readme.io/docs/notifications-overview) | 2026-12-08 | One-click checkin; expected-checkin deadline notices |
| 9 | Repair management | Partially available | [S1](https://snipeitapp.com/product), [S8](https://snipe-it.readme.io/reference/api-overview) | 2026-12-08 | Maintenance records in the history and a maintenances API; no repair workflow or vendor dispatch described |
| 10 | Vendor management | Partially available | [S8](https://snipe-it.readme.io/reference/api-overview), [S1](https://snipeitapp.com/product) | 2026-12-08 | Supplier records and import; no vendor communication or scoring described |
| 11 | Approval workflows | Partially available | [S1](https://snipeitapp.com/product), [S4](https://snipe-it.readme.io/docs/notifications-overview) | 2026-12-08 | Requestable assets with admin request notices and optional acceptance; no multi-step approval chain described |
| 12 | Audit trail | Fully available | [S1](https://snipeitapp.com/product), [S4](https://snipe-it.readme.io/docs/notifications-overview) | 2026-12-08 | Full history of checkouts, checkins and maintenance; built-in auditing with due and overdue alerts. Field-level old → new capture is not stated |
| 13 | QR / barcode | Fully available | [S1](https://snipeitapp.com/product), [S2](https://snipeitapp.com/faq) | 2026-12-08 | QR code label generation; works with standard USB and Bluetooth barcode scanners |
| 14 | Mobile support | Partially available | [S1](https://snipeitapp.com/product), [S9](https://snipe-it.readme.io/docs/snipe-it-mobile) | 2026-12-08 | Mobile-friendly web; the official app is **in beta** on iOS and Android (scan, check in/out, audit) |
| 15 | Asset discovery | Not available | [S2](https://snipeitapp.com/faq) | 2026-12-08 | FAQ: no network or asset discovery agent is provided; integration is by REST API and MDM/RMM sync adapters |
| 16 | Location tracking | Partially available | [S1](https://snipeitapp.com/product) | 2026-12-08 | Physical location shown per asset; no live or GPS tracking described |
| 17 | CMDB | Requires verification | [S1](https://snipeitapp.com/product) | 2026-12-08 | No configuration-item relationships or dependency mapping described; no statement that they are absent |
| 18 | Integrations | Fully available | [S1](https://snipeitapp.com/product) | 2026-12-08 | About 20 MDM/RMM sync adapters (Jamf, Intune, Kandji and others), Slack, Teams, Jira, LDAP/AD, SCIM |
| 19 | API and webhooks | Fully available | [S1](https://snipeitapp.com/product), [S5](https://snipe-it.readme.io/docs/webhook-integration), [S8](https://snipe-it.readme.io/reference/api-overview) | 2026-12-08 | JSON REST API. Outbound webhooks to Slack, Google Workspace, Teams or compatible endpoints are documented for check-in/out events only |
| 20 | Notifications | Fully available | [S4](https://snipe-it.readme.io/docs/notifications-overview) | 2026-12-08 | Email and Slack for checkout/checkin, acceptance, expected checkin, expiry, low inventory, audits and requests |
| 21 | Reporting | Partially available | [S1](https://snipeitapp.com/product), [S4](https://snipe-it.readme.io/docs/notifications-overview) | 2026-12-08 | Import/export and emailed reports (expiring licences, low inventory, upcoming audits); a custom or scheduled report builder is not described in the pages reviewed |
| 22 | Security | Fully available | [S3](https://snipeitapp.com/security), [S6](https://snipe-it.readme.io/docs/two-factor-authentication), [S7](https://snipe-it.readme.io/docs/saml) | 2026-12-08 | TOTP two-factor (disabled, selective or required), SAML SSO, LDAP/AD, bcrypt, AES-256 encrypted fields |
| 23 | User roles | Fully available | [S1](https://snipeitapp.com/product) | 2026-12-08 | Role-based groups with granular permissions |
| 24 | Automation | Partially available | [S1](https://snipeitapp.com/product), [S4](https://snipe-it.readme.io/docs/notifications-overview) | 2026-12-08 | Scheduled alert commands, kits, cron backups; no workflow or rules engine described |
| 25 | AI capabilities | Partially available | [S12](https://snipe-it.readme.io/docs/mcp-server), [S14](https://github.com/grokability/snipe-it) | 2026-12-08 | Official MCP server for external AI tools; no built-in AI features described |
| 26 | SaaS readiness | Fully available | [S2](https://snipeitapp.com/faq), [S3](https://snipeitapp.com/security), [S10](https://snipe-it.readme.io/docs/multi-tenancy-ish) | 2026-12-08 | Hosted plans from USD 39.99 a month on AWS regions. Each hosted customer has its own database (no multi-tenancy); optional multiple-company separation inside one install |

### 5.2 ManageEngine AssetExplorer

| # | Feature | Label | Evidence | Checked | Explanation or limitation |
|---|---|---|---|---|---|
| 1 | Hardware asset management | Fully available | [M1](https://www.manageengine.com/products/asset-explorer/) | 2026-12-08 | Agent and agentless discovery and hardware inventory across sites |
| 2 | Software asset management | Fully available | [M1](https://www.manageengine.com/products/asset-explorer/), [M2](https://www.manageengine.com/products/asset-explorer/software-asset-management.html) | 2026-12-08 | Software inventory with reconciliation; many licence types |
| 3 | Licence compliance | Fully available | [M2](https://www.manageengine.com/products/asset-explorer/software-asset-management.html) | 2026-12-08 | Under, over and compliant chart; prohibited-software detection |
| 4 | AI expense tracking | Requires verification | [M1](https://www.manageengine.com/products/asset-explorer/), [M6](https://www.manageengine.com/products/asset-explorer/roadmap.html) | 2026-12-08 | No AI-tool spend feature described. Nearest: Microsoft 365 subscription integration and a roadmap item on unused Office 365 subscriptions. Absence is not an official statement |
| 5 | Asset lifecycle | Fully available | [M3](https://www.manageengine.com/products/asset-explorer/it-asset-life-cycle-management.html) | 2026-12-08 | Procurement to disposal states, depreciation, total cost of ownership |
| 6 | Procurement | Fully available | [M1](https://www.manageengine.com/products/asset-explorer/), [M3](https://www.manageengine.com/products/asset-explorer/it-asset-life-cycle-management.html), [M9](https://www.manageengine.com/products/asset-explorer/cloud/whats-new.html) | 2026-12-08 | Purchase orders with a predefined workflow, approvals and cost centres; cloud notes show invoices, payment and received items on a purchase order. Quote management and PO returns are on the roadmap |
| 7 | Asset assignment | Fully available | [M1](https://www.manageengine.com/products/asset-explorer/) | 2026-12-08 | Assign assets, auto-assign from login history, asset acknowledgements |
| 8 | Returns | Partially available | [M1](https://www.manageengine.com/products/asset-explorer/), [M6](https://www.manageengine.com/products/asset-explorer/roadmap.html) | 2026-12-08 | Asset states and loans are described; barcode/QR check-in and check-out tracking is listed on the roadmap as planned |
| 9 | Repair management | Requires verification | [M3](https://www.manageengine.com/products/asset-explorer/it-asset-life-cycle-management.html) | 2026-12-08 | Contracts and expiry notices for assets are described; no repair or maintenance workflow found in the pages reviewed |
| 10 | Vendor management | Fully available | [M1](https://www.manageengine.com/products/asset-explorer/), [M6](https://www.manageengine.com/products/asset-explorer/roadmap.html) | 2026-12-08 | Purchase and vendor management stated as included; vendor black-listing is only a planned roadmap item |
| 11 | Approval workflows | Fully available | [M3](https://www.manageengine.com/products/asset-explorer/it-asset-life-cycle-management.html), [M4](https://www.manageengine.com/products/asset-explorer/sp-readme.html) | 2026-12-08 | Purchase order approvals; release notes describe approval levels, a self-approval setting and approver actions |
| 12 | Audit trail | Fully available | [M7](https://www.manageengine.com/products/asset-explorer/security-specifications.html) | 2026-12-08 | The audit module records all user actions; alerts for access, change, deletion and permission changes |
| 13 | QR / barcode | Fully available | [M1](https://www.manageengine.com/products/asset-explorer/), [M5](https://www.manageengine.com/products/asset-explorer/mobile-app.html) | 2026-12-08 | Barcode, QR and RFID scanner support; the app imports assets by barcode or QR; QR-based audit and check-in/out are roadmap items |
| 14 | Mobile support | Fully available | [M5](https://www.manageengine.com/products/asset-explorer/mobile-app.html) | 2026-12-08 | iOS and Android app |
| 15 | Asset discovery | Fully available | [M1](https://www.manageengine.com/products/asset-explorer/), [M8](https://www.manageengine.com/products/asset-explorer/on-premises-vs-cloud.html) | 2026-12-08 | Agent-based and agentless discovery. The cloud comparison page (updated 30 September 2024) lists the Windows agent-based scan as beta in the Cloud edition |
| 16 | Location tracking | Partially available | [M5](https://www.manageengine.com/products/asset-explorer/mobile-app.html), [M6](https://www.manageengine.com/products/asset-explorer/roadmap.html) | 2026-12-08 | Sites and location fields, search by location in the app; RFID location tracking is a roadmap item |
| 17 | CMDB | Fully available | [M1](https://www.manageengine.com/products/asset-explorer/), [M10](https://www.manageengine.com/products/asset-explorer/features.html) | 2026-12-08 | About 50 predefined configuration types, relationships and business views |
| 18 | Integrations | Fully available | [M1](https://www.manageengine.com/products/asset-explorer/) | 2026-12-08 | Endpoint Central, Zoho Analytics, Microsoft 365, SolarWinds, Lansweeper, Zapier |
| 19 | API and webhooks | Fully available | [M1](https://www.manageengine.com/products/asset-explorer/), [M9](https://www.manageengine.com/products/asset-explorer/cloud/whats-new.html) | 2026-12-08 | REST API (V3 API items on the roadmap), custom functions and webhooks; cloud notes mention webhook endpoints |
| 20 | Notifications | Fully available | [M2](https://www.manageengine.com/products/asset-explorer/software-asset-management.html), [M4](https://www.manageengine.com/products/asset-explorer/sp-readme.html) | 2026-12-08 | Notification emails for licence and asset expiry; asset notification rules |
| 21 | Reporting | Fully available | [M1](https://www.manageengine.com/products/asset-explorer/), [M4](https://www.manageengine.com/products/asset-explorer/sp-readme.html) | 2026-12-08 | Built-in reports, live dashboards, query reports; scheduled reports appear in release notes |
| 22 | Security | Fully available | [M7](https://www.manageengine.com/products/asset-explorer/security-specifications.html), [M4](https://www.manageengine.com/products/asset-explorer/sp-readme.html) | 2026-12-08 | SAML 2.0 SSO, configurable account lockout, role-based access. Two-factor appears in release notes (an enhancement and a fixed bypass flaw) but not on the security page |
| 23 | User roles | Fully available | [M7](https://www.manageengine.com/products/asset-explorer/security-specifications.html), [M4](https://www.manageengine.com/products/asset-explorer/sp-readme.html) | 2026-12-08 | Role-based access control; named roles and privileges in release notes |
| 24 | Automation | Fully available | [M1](https://www.manageengine.com/products/asset-explorer/) | 2026-12-08 | No-code and low-code automations, business rules, custom triggers, visual lifecycle designer |
| 25 | AI capabilities | Requires verification | [M4](https://www.manageengine.com/products/asset-explorer/sp-readme.html) | 2026-12-08 | Only a release-note line about indexing for "Zia search"; no product page describes AI features for AssetExplorer |
| 26 | SaaS readiness | Fully available | [M1](https://www.manageengine.com/products/asset-explorer/), [M8](https://www.manageengine.com/products/asset-explorer/on-premises-vs-cloud.html), [M11](https://www.manageengine.com/products/asset-explorer/cloud.html) | 2026-12-08 | Cloud (SaaS) and on-premises editions; cloud hosted in vendor data centres |

### 5.3 Freshservice ITAM

| # | Feature | Label | Evidence | Checked | Explanation or limitation |
|---|---|---|---|---|---|
| 1 | Hardware asset management | Fully available | [F1](https://www.freshworks.com/freshservice/it-asset-management/), [F12](https://www.freshworks.com/freshservice/it-asset-management/hardware-asset-management/) | 2026-12-08 | Request and procurement to deployment and decommissioning; Growth plan and above |
| 2 | Software asset management | Fully available | [F1](https://www.freshworks.com/freshservice/it-asset-management/), [F3](https://www.freshworks.com/freshservice/itam/pricing/), [F11](https://www.freshworks.com/freshservice/it-asset-management/software-asset-management/) | 2026-12-08 | Software asset management and SaaS discovery in the Pro plan and above |
| 3 | Licence compliance | Fully available | [F11](https://www.freshworks.com/freshservice/it-asset-management/software-asset-management/), [F3](https://www.freshworks.com/freshservice/itam/pricing/) | 2026-12-08 | Installed software, entitlements and usage for compliance; Pro and above |
| 4 | AI expense tracking | Partially available | [F1](https://www.freshworks.com/freshservice/it-asset-management/), [F11](https://www.freshworks.com/freshservice/it-asset-management/software-asset-management/) | 2026-12-08 | SaaS management covers usage, licences, shadow IT and spend; nothing specific to AI-tool spend found |
| 5 | Asset lifecycle | Fully available | [F1](https://www.freshworks.com/freshservice/it-asset-management/), [F12](https://www.freshworks.com/freshservice/it-asset-management/hardware-asset-management/) | 2026-12-08 | Procurement through retirement with an audit trail |
| 6 | Procurement | Fully available | [F2](https://www.freshworks.com/freshservice/it-asset-management/purchase-order-management/), [F3](https://www.freshworks.com/freshservice/itam/pricing/) | 2026-12-08 | Purchase orders with multi-stage approvals, item costs and taxes, inventory replenishment and receipts; Pro plan and above |
| 7 | Asset assignment | Fully available | [F5](https://support.freshservice.com/support/solutions/articles/50000011872-what-is-freshservice-it-asset-management), [F10](https://api.freshservice.com/) | 2026-12-08 | Ownership tracked; the API exposes asset assignment history with permanent or loaner usage |
| 8 | Returns | Requires verification | [F1](https://www.freshworks.com/freshservice/it-asset-management/), [F5](https://support.freshservice.com/support/solutions/articles/50000011872-what-is-freshservice-it-asset-management) | 2026-12-08 | Ownership and lifecycle tracking are described, but no check-in or return workflow was found |
| 9 | Repair management | Partially available | [F6](https://support.freshservice.com/support/solutions/articles/233758-introduction-to-configuration-management-database-cmdb-) | 2026-12-08 | Asset detail shows maintenance, support and disposal costs and linked requests; no dedicated repair workflow described |
| 10 | Vendor management | Fully available | [F6](https://support.freshservice.com/support/solutions/articles/233758-introduction-to-configuration-management-database-cmdb-), [F10](https://api.freshservice.com/) | 2026-12-08 | Vendor records, contracts with vendors, vendors API |
| 11 | Approval workflows | Fully available | [F2](https://www.freshworks.com/freshservice/it-asset-management/purchase-order-management/), [F6](https://support.freshservice.com/support/solutions/articles/233758-introduction-to-configuration-management-database-cmdb-), [F9](https://support.freshservice.com/support/solutions/articles/50000008911-detailed-list-of-features-accessible-to-business-agents) | 2026-12-08 | Multi-stage purchase-order approvals, contract approval, approval workflows in automation |
| 12 | Audit trail | Fully available | [F8](https://support.freshservice.com/support/solutions/articles/232444-audit-log), [F10](https://api.freshservice.com/) | 2026-12-08 | Audit log of administrative, security and configuration changes with user and IP, export and API; 6-month retention on all plans. Ticket, problem and change events sit in their own Activity views |
| 13 | QR / barcode | Partially available | [F7](https://support.freshservice.com/support/solutions/articles/207729-using-the-freshservice-mobile-app-to-scan-barcodes-and-qr-codes) | 2026-12-08 | The mobile app scans barcodes and QR codes to add or audit an asset; label generation is not described. The article is dated 30 January 2018 and sits under the "Classic" asset module |
| 14 | Mobile support | Fully available | [F4](https://www.freshworks.com/freshservice/features/), [F7](https://support.freshservice.com/support/solutions/articles/207729-using-the-freshservice-mobile-app-to-scan-barcodes-and-qr-codes) | 2026-12-08 | Mobile app for iOS and Android |
| 15 | Asset discovery | Fully available | [F1](https://www.freshworks.com/freshservice/it-asset-management/), [F3](https://www.freshworks.com/freshservice/itam/pricing/) | 2026-12-08 | Agent-based and agentless discovery for Windows, Mac, Linux, network, cloud and storage; Growth plan and above |
| 16 | Location tracking | Partially available | [F5](https://support.freshservice.com/support/solutions/articles/50000011872-what-is-freshservice-it-asset-management), [F6](https://support.freshservice.com/support/solutions/articles/233758-introduction-to-configuration-management-database-cmdb-) | 2026-12-08 | Location is an asset property; no live or GPS tracking described |
| 17 | CMDB | Fully available | [F6](https://support.freshservice.com/support/solutions/articles/233758-introduction-to-configuration-management-database-cmdb-), [F3](https://www.freshworks.com/freshservice/itam/pricing/) | 2026-12-08 | CMDB with relationships in the Growth plan; dependency mapping in Enterprise |
| 18 | Integrations | Fully available | [F4](https://www.freshworks.com/freshservice/features/) | 2026-12-08 | Marketplace of apps; Slack and Microsoft Teams integrations |
| 19 | API and webhooks | Fully available | [F10](https://api.freshservice.com/), [F9](https://support.freshservice.com/support/solutions/articles/50000008911-detailed-list-of-features-accessible-to-business-agents) | 2026-12-08 | REST API v2 with assets, purchase orders, contracts, vendors and audit logs; API key and OAuth 2.0. Webhooks are listed among agent features; the plan scope is not stated |
| 20 | Notifications | Requires verification | [F4](https://www.freshworks.com/freshservice/features/), [F2](https://www.freshworks.com/freshservice/it-asset-management/purchase-order-management/) | 2026-12-08 | Slack/Teams integration and contract-expiry tracking are mentioned; no page reviewed describes the asset notification options |
| 21 | Reporting | Fully available | [F9](https://support.freshservice.com/support/solutions/articles/50000008911-detailed-list-of-features-accessible-to-business-agents), [F4](https://www.freshworks.com/freshservice/features/) | 2026-12-08 | Custom reports and dashboards; scheduled reports and advanced filters (Analytics Pro) |
| 22 | Security | Fully available | [F9](https://support.freshservice.com/support/solutions/articles/50000008911-detailed-list-of-features-accessible-to-business-agents), [F8](https://support.freshservice.com/support/solutions/articles/232444-audit-log) | 2026-12-08 | SSO on the Pro and Enterprise plans; 2FA toggles are logged in the audit log; SOC 2 and GDPR listed |
| 23 | User roles | Fully available | [F9](https://support.freshservice.com/support/solutions/articles/50000008911-detailed-list-of-features-accessible-to-business-agents) | 2026-12-08 | Agent roles with differing access (for example business agents) |
| 24 | Automation | Fully available | [F4](https://www.freshworks.com/freshservice/features/), [F9](https://support.freshservice.com/support/solutions/articles/50000008911-detailed-list-of-features-accessible-to-business-agents) | 2026-12-08 | No-code workflow automation, business rules, scheduler, approval workflows |
| 25 | AI capabilities | Partially available | [F1](https://www.freshworks.com/freshservice/it-asset-management/) | 2026-12-08 | Freddy AI Copilot and Agent for incident context and software requests; aimed at service management, not asset analysis |
| 26 | SaaS readiness | Fully available | [F1](https://www.freshworks.com/freshservice/it-asset-management/), [F3](https://www.freshworks.com/freshservice/itam/pricing/) | 2026-12-08 | SaaS product; ITAM sold as an add-on or standalone. "74,000+ businesses" is the vendor's own claim |

### 5.4 Asset Panda

| # | Feature | Label | Evidence | Checked | Explanation or limitation |
|---|---|---|---|---|---|
| 1 | Hardware asset management | Fully available | [A1](https://www.assetpanda.com/faq/), [A12](https://www.assetpanda.com/solutions/it-asset-tracking/) | 2026-12-08 | Asset records, assignments, inspections, maintenance; IT device tracking |
| 2 | Software asset management | Partially available | [A12](https://www.assetpanda.com/solutions/it-asset-tracking/), [A10](https://www.assetpanda.com/resource-center/blog/software-asset-management-best-practices/) | 2026-12-08 | Licence keys, seats, vendors and expiries tracked; no installed-software inventory described |
| 3 | Licence compliance | Partially available | [A12](https://www.assetpanda.com/solutions/it-asset-tracking/), [A10](https://www.assetpanda.com/resource-center/blog/software-asset-management-best-practices/) | 2026-12-08 | Seats and renewal reminders; no installed-versus-entitled comparison described |
| 4 | AI expense tracking | Requires verification | [A1](https://www.assetpanda.com/faq/), [A5](https://www.assetpanda.com/asset-intelligence-platform/) | 2026-12-08 | Ursa AI is an assistant for questions and workflows; no AI-tool spend tracking described. Absence is not an official statement |
| 5 | Asset lifecycle | Fully available | [A1](https://www.assetpanda.com/faq/), [A5](https://www.assetpanda.com/asset-intelligence-platform/) | 2026-12-08 | Lifecycle history, deployment through return, warranty and end-of-life dates |
| 6 | Procurement | Partially available | [A13](https://www.assetpanda.com/products/asset-panda-for-local-government/), [A9](https://prohelp.assetpanda.com/release-notes/2025-release-notes/may-2025-release-notes) | 2026-12-08 | Purchase orders and invoices kept on records; the ServiceNow integration imports purchase orders and contracts; no PO approval workflow described |
| 7 | Asset assignment | Fully available | [A1](https://www.assetpanda.com/faq/) | 2026-12-08 | Assignments and check-in/check-out workflows |
| 8 | Returns | Fully available | [A1](https://www.assetpanda.com/faq/), [A4](https://www.assetpanda.com/solutions/barcode-tracking/) | 2026-12-08 | Scan to check an item back in; offline changes sync later |
| 9 | Repair management | Fully available | [A5](https://www.assetpanda.com/asset-intelligence-platform/), [A3](https://www.assetpanda.com/solutions/asset-management/) | 2026-12-08 | Maintenance management, preventive maintenance, repair tracking, inspections |
| 10 | Vendor management | Partially available | [A12](https://www.assetpanda.com/solutions/it-asset-tracking/), [A8](https://www.assetpanda.com/integrations/) | 2026-12-08 | Vendor details held on records; the NetSuite integration syncs vendor data; no vendor management module described |
| 11 | Approval workflows | Partially available | [A3](https://www.assetpanda.com/solutions/asset-management/), [A1](https://www.assetpanda.com/faq/) | 2026-12-08 | Approvals can be configured with forms and permissions; approval design is handled in a custom quote and its details are not published |
| 12 | Audit trail | Fully available | [A6](https://help.assetpanda.com/Audit.html), [A3](https://www.assetpanda.com/solutions/asset-management/), [A9](https://prohelp.assetpanda.com/release-notes/2025-release-notes/may-2025-release-notes) | 2026-12-08 | Asset and change history, scan-based audits, form submission logs |
| 13 | QR / barcode | Fully available | [A4](https://www.assetpanda.com/solutions/barcode-tracking/), [A1](https://www.assetpanda.com/faq/) | 2026-12-08 | Barcode and QR scanning in the iOS/Android app; own labels can be generated and printed |
| 14 | Mobile support | Fully available | [A1](https://www.assetpanda.com/faq/), [A4](https://www.assetpanda.com/solutions/barcode-tracking/) | 2026-12-08 | iOS and Android apps with offline work |
| 15 | Asset discovery | Requires verification | [A11](https://www.assetpanda.com/pressroom/), [A8](https://www.assetpanda.com/integrations/) | 2026-12-08 | A press-release headline of 12 November 2026 announces "Auto Discovery"; its content and scope could not be read. Device inventory otherwise comes through integrations such as Intune and Jamf |
| 16 | Location tracking | Partially available | [A6](https://help.assetpanda.com/Audit.html) | 2026-12-08 | Locations on records; GPS coordinates can be recorded when an item is scanned in an audit |
| 17 | CMDB | Requires verification | [A9](https://prohelp.assetpanda.com/release-notes/2025-release-notes/may-2025-release-notes) | 2026-12-08 | No CMDB or dependency mapping described; the ServiceNow integration brings tickets, services and purchase data in |
| 18 | Integrations | Fully available | [A8](https://www.assetpanda.com/integrations/), [A2](https://www.assetpanda.com/our-technology/) | 2026-12-08 | Intune, Jamf Pro, Entra ID, ServiceNow, Okta, QuickBooks, Zapier and more; availability varies by integration and plan |
| 19 | API and webhooks | Fully available | [A2](https://www.assetpanda.com/our-technology/), [A8](https://www.assetpanda.com/integrations/) | 2026-12-08 | API, webhooks and SFTP |
| 20 | Notifications | Fully available | [A1](https://www.assetpanda.com/faq/), [A6](https://help.assetpanda.com/Audit.html) | 2026-12-08 | Configurable notifications; audit reminders |
| 21 | Reporting | Fully available | [A3](https://www.assetpanda.com/solutions/asset-management/), [A1](https://www.assetpanda.com/faq/) | 2026-12-08 | Configurable reports; scheduled reports from the current record |
| 22 | Security | Partially available | [A7](https://www.assetpanda.com/public-security-information/), [A2](https://www.assetpanda.com/our-technology/) | 2026-12-08 | Role-based permissions, encryption, audit logs, SOC 2 Type II (certified February 2023). Sign-in SSO and two-factor are not confirmed (Okta and Entra ID are listed as integrations) |
| 23 | User roles | Fully available | [A2](https://www.assetpanda.com/our-technology/), [A1](https://www.assetpanda.com/faq/) | 2026-12-08 | Role-based permissions; unlimited users |
| 24 | Automation | Fully available | [A1](https://www.assetpanda.com/faq/), [A9](https://prohelp.assetpanda.com/release-notes/2025-release-notes/may-2025-release-notes) | 2026-12-08 | No-code automations and workflows |
| 25 | AI capabilities | Fully available | [A1](https://www.assetpanda.com/faq/), [A5](https://www.assetpanda.com/asset-intelligence-platform/) | 2026-12-08 | Ursa AI: plain-language questions, form/filter/automation building, import help, AI inspections. Availability and usage allowances vary by plan |
| 26 | SaaS readiness | Fully available | [A1](https://www.assetpanda.com/faq/), [A7](https://www.assetpanda.com/public-security-information/), [A11](https://www.assetpanda.com/pressroom/) | 2026-12-08 | Cloud platform on AWS; Canadian data hosting announced October 2026 |

## 6. Prioritised roadmap (proposed future opportunities only)

**None of these items is an approved development task.** They are proposals for management to consider. Nothing here has been started, scheduled or costed, and each would need its own decision and requirements before any work begins.

| Priority | Proposed opportunity | Why | Dependencies and notes |
|---|---|---|---|
| **Must have** | Two-factor authentication; SSO (Google or Microsoft) | Security baseline for SaaS and enterprise buyers; 3 of 4 competitors document both | No known dependency. Not implemented today |
| **Must have** | QR labels and scanning, to open, audit and check out an asset | 3 of 4 competitors offer it fully and the fourth partially; first step of location tracking | **May depend on Task 2 (asset location), which is separately paused.** Not implemented today |
| **Should have** | Purchase-order enhancements: a PO record linking approval → quotation → PO → invoice import, and a goods-receipt record | Closes the gap shown in row 6 | Builds on the order reference already on the approval request |
| **Should have** | Scheduled email reports and saved custom reports | Expected by managers and Accounts; documented at 3 of 4 competitors | Not implemented today |
| **Should have** | Public API: API keys and outbound webhooks | Integrations without custom work | Not implemented today |
| **Should have** | Measure invoice-reading accuracy on real invoices; decide whether an AI provider is wanted | Scanned-invoice reading already exists in development | Needs about 20 real invoices and a management decision |
| **Differentiating** | AI spend governance alerts; asset passport; vendor scorecards | Strengths not described in the competitor sources reviewed | |
| **Future enterprise** | Tenant isolation, billing and self-signup (SaaS); discovery agent or MDM integration; CMDB-lite | Required for SaaS scale, not for the current company rollout | |

**Operational, not a development item:** applying the pending migrations (section 2.2), configuring approvers and SMTP, and deploying. These are separate decisions for management and are not part of this research.

## 7. Sources

All links below were opened on 8 December 2026 and returned a readable page. Three pages redirect, and the final addresses are used: `assetpanda.com/security/` now lives at `public-security-information`, `assetpanda.com/solutions/it-asset-management/` at `it-asset-tracking`, and Snipe-IT's `docs/licenses` at `reference/licenses`. Vendor pages are their own marketing or documentation; they describe what the vendor says the product does.

**Snipe-IT** (S)

- S1 [Product features](https://snipeitapp.com/product)
- S2 [FAQ](https://snipeitapp.com/faq)
- S3 [Security](https://snipeitapp.com/security)
- S4 [Notifications overview](https://snipe-it.readme.io/docs/notifications-overview)
- S5 [Webhook integration](https://snipe-it.readme.io/docs/webhook-integration)
- S6 [Two-factor authentication](https://snipe-it.readme.io/docs/two-factor-authentication)
- S7 [SAML](https://snipe-it.readme.io/docs/saml)
- S8 [API overview](https://snipe-it.readme.io/reference/api-overview)
- S9 [Snipe-IT Mobile](https://snipe-it.readme.io/docs/snipe-it-mobile)
- S10 [Multi-tenancy (ish)](https://snipe-it.readme.io/docs/multi-tenancy-ish)
- S11 [Depreciation types](https://snipe-it.readme.io/docs/depreciation-types)
- S12 [MCP server](https://snipe-it.readme.io/docs/mcp-server)
- S13 [Licenses (API reference)](https://snipe-it.readme.io/reference/licenses)
- S14 [Official GitHub repository](https://github.com/grokability/snipe-it)

**ManageEngine AssetExplorer** (M)

- M1 [Product](https://www.manageengine.com/products/asset-explorer/)
- M2 [Software asset management](https://www.manageengine.com/products/asset-explorer/software-asset-management.html)
- M3 [IT asset life cycle management](https://www.manageengine.com/products/asset-explorer/it-asset-life-cycle-management.html)
- M4 [Service pack release notes (7.8, 4 December 2026)](https://www.manageengine.com/products/asset-explorer/sp-readme.html)
- M5 [Mobile app](https://www.manageengine.com/products/asset-explorer/mobile-app.html)
- M6 [Roadmap](https://www.manageengine.com/products/asset-explorer/roadmap.html)
- M7 [Security specifications](https://www.manageengine.com/products/asset-explorer/security-specifications.html)
- M8 [On-premises vs Cloud](https://www.manageengine.com/products/asset-explorer/on-premises-vs-cloud.html)
- M9 [Cloud what's new](https://www.manageengine.com/products/asset-explorer/cloud/whats-new.html)
- M10 [Features](https://www.manageengine.com/products/asset-explorer/features.html)
- M11 [Cloud edition](https://www.manageengine.com/products/asset-explorer/cloud.html)

**Freshservice ITAM** (F)

- F1 [IT asset management](https://www.freshworks.com/freshservice/it-asset-management/)
- F2 [Purchase order management](https://www.freshworks.com/freshservice/it-asset-management/purchase-order-management/)
- F3 [ITAM pricing](https://www.freshworks.com/freshservice/itam/pricing/)
- F4 [Features](https://www.freshworks.com/freshservice/features/)
- F5 [What is Freshservice ITAM](https://support.freshservice.com/support/solutions/articles/50000011872-what-is-freshservice-it-asset-management)
- F6 [CMDB introduction](https://support.freshservice.com/support/solutions/articles/233758-introduction-to-configuration-management-database-cmdb-)
- F7 [Mobile scanning of barcodes and QR codes (2018)](https://support.freshservice.com/support/solutions/articles/207729-using-the-freshservice-mobile-app-to-scan-barcodes-and-qr-codes)
- F8 [Audit log](https://support.freshservice.com/support/solutions/articles/232444-audit-log)
- F9 [Features accessible to business agents (May 2024)](https://support.freshservice.com/support/solutions/articles/50000008911-detailed-list-of-features-accessible-to-business-agents)
- F10 [API reference](https://api.freshservice.com/)
- F11 [Software asset management](https://www.freshworks.com/freshservice/it-asset-management/software-asset-management/)
- F12 [Hardware asset management](https://www.freshworks.com/freshservice/it-asset-management/hardware-asset-management/)

**Asset Panda** (A)

- A1 [FAQ](https://www.assetpanda.com/faq/)
- A2 [Technology](https://www.assetpanda.com/our-technology/)
- A3 [Asset management](https://www.assetpanda.com/solutions/asset-management/)
- A4 [Barcode tracking](https://www.assetpanda.com/solutions/barcode-tracking/)
- A5 [Asset intelligence platform](https://www.assetpanda.com/asset-intelligence-platform/)
- A6 [Audit help](https://help.assetpanda.com/Audit.html)
- A7 [Security information](https://www.assetpanda.com/public-security-information/)
- A8 [Integrations](https://www.assetpanda.com/integrations/)
- A9 [May 2025 release notes](https://prohelp.assetpanda.com/release-notes/2025-release-notes/may-2025-release-notes)
- A10 [Software asset management best practices](https://www.assetpanda.com/resource-center/blog/software-asset-management-best-practices/)
- A11 [Press room](https://www.assetpanda.com/pressroom/)
- A12 [IT asset tracking](https://www.assetpanda.com/solutions/it-asset-tracking/)
- A13 [Local government](https://www.assetpanda.com/products/asset-panda-for-local-government/)

## 8. Change summary and unresolved verification items

### 8.1 What changed in this refresh (8 December 2026)

Corrections to statements about our application (each checked against the code or project documents):

| Earlier statement (26 November) | Corrected statement |
|---|---|
| Approvals: "configurable chains by type and amount, reminders, escalation, self-approval guard" | Named approvers per stage; the same chain whatever the amount; no backups or escalation; first response wins; a late stage emails the requester, who can resend. The self-approval guard is on by default and is a setting |
| Disposal: "impossible without an approved request" | Disposal needs approval only when the setting `require_disposal_approval` is on; the default is off |
| Procurement: "no PO record or goods receipt" | The approval request does hold an order reference, order vendor, order note and "ordered by". Still missing: a separate PO record, a goods-receipt record, and a link between the order and the invoice import |
| Invoice OCR listed as a gap | Scanned-invoice reading with RapidOCR was built in item 6 (development); what remains is accuracy on real invoices and the AI-provider decision |
| "Camera capture for condition photos" | There is no dedicated camera-capture control. The photo field is a standard image file input; a phone browser may offer its camera |
| "New tables carry `organization_id`" | Only 5 of 39 tables have it, nullable and not enforced |
| "Mandatory photo proof on returns and repair dispatch" | Photo evidence is for the IT Admin department only (an Admin role alone does not pass); the rule is set by an Admin or IT Admin; an override is recorded with its reason |
| "Branch `Radheshyam`, uncommitted work included" | The work is committed; commits and pull requests are named in section 2.1. Committed is not deployed |
| "Where we are ahead" stated as fact | Reworded as "appears ahead", resting on the sources reviewed |

Other changes:

- Replaced the labels Full, Partial, None, Verify and None found with the four required labels.
- Added section 2 (development versus production status, pending migrations kept separate), the evidence log (section 5, 104 rows) and the research date.
- Every competitor cell was re-checked on official pages. Cells that moved include: Snipe-IT procurement (None → Requires verification, because the FAQ line is about payment methods), Snipe-IT webhooks (found in the official documentation), Freshservice audit trail (Verify → Fully available), Freshservice returns (Full → Requires verification, no returns workflow found), ManageEngine returns (Full → Partially available), Freshservice QR/barcode (Full → Partially available) and several "None found" cells (now Requires verification, since absence from a page is not a vendor statement).
- Removed the third-party Snipe-IT webhook receiver from the sources (not an official source) and added official documentation pages.
- The roadmap is now labelled as proposals only and notes that QR scanning may depend on paused Task 2.
- Coverage checks: all 26 comparison areas remain; the five opportunity groups and the prioritised roadmap are kept.

### 8.2 Unresolved verification items

**Competitor cells still at Requires verification** (11 cells; the official pages reviewed do not settle them, and trial accounts or vendor contact are outside this task):

| Competitor | Area | What is missing |
|---|---|---|
| Snipe-IT | 4 AI expense tracking | No spend feature described; no statement of absence |
| Snipe-IT | 6 Procurement | Supplier records only; no purchase-order statement either way |
| Snipe-IT | 17 CMDB | No relationship or dependency mapping described |
| ManageEngine | 4 AI expense tracking | Nothing AI-specific found |
| ManageEngine | 9 Repair management | No repair workflow found; only contracts and expiry notices |
| ManageEngine | 25 AI capabilities | One release-note line about "Zia search" indexing |
| Freshservice | 8 Returns | No check-in or return workflow found |
| Freshservice | 20 Notifications | Asset notification options not described on pages reviewed |
| Asset Panda | 4 AI expense tracking | Nothing AI-spend-specific found |
| Asset Panda | 15 Asset discovery | "Auto Discovery" (12 November 2026) is a headline; the content was not readable |
| Asset Panda | 17 CMDB | Not described |

**Other limitations to keep in mind**

- Freshservice mobile scanning rests on a 2018 article for the "Classic" asset module; label generation is not documented.
- ManageEngine two-factor sign-in is evidenced only by release notes; the cloud comparison page is dated 30 September 2024.
- Asset Panda sign-in SSO and two-factor are not confirmed; its approval design is not published.
- Several Freshservice, ManageEngine and Asset Panda capabilities depend on the plan or edition.
- Our own side: production state of every feature (section 2), real email delivery, the TasQBerry link with the real system and invoice reading on real vendor invoices all remain Requires verification.
