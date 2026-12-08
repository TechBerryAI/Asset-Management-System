# Market benchmarking and gap assessment (plan item 7, round 2)

Prepared 26 November 2026. Compared products: Snipe-IT, ManageEngine AssetExplorer, Freshservice (ITAM), Asset Panda.

## How to read this

- **Our application** was checked against the code in this repository (branch `Radheshyam`, uncommitted work included), not against plans.
- **Competitors** were checked against their own product pages, help articles and release notes (listed under Sources). These are vendor statements; no trial accounts were used. Where the vendor material was missing, unclear or contradictory the cell says **Requires verification**.
- Ratings: **Full** (fully available), **Partial** (partially available), **None** (not available), **Verify** (requires verification).
- Editions matter: Freshservice puts contracts, purchase orders, SaaS discovery and software asset management in the Pro tier and above; AssetExplorer Cloud and On-premises differ.

## Feature comparison

| Area | Our application | Snipe-IT | ManageEngine AssetExplorer | Freshservice ITAM | Asset Panda |
|---|---|---|---|---|---|
| Hardware asset management | Full: types, specifications, health score, useful life, warranty, attachments | Full | Full | Full | Full |
| Software asset management | Full: products, subscriptions, seats, allocations, renewals, cost history | Partial: licences, seats, expiry alerts | Full: licence types, compliance audit, usage | Full (Pro and above) | Verify |
| Software licence compliance | Partial: seat cap enforced, unused seats; no install scanning | Partial | Full: installs vs licences, under/over-licensed chart | Full (Pro and above) | Verify |
| AI application expense tracking | **Full: dedicated AI spend dashboard, by tool/department, trend, unused-seat saving, view-only roles** | None | None found | Partial: SaaS spend and shadow IT (Pro) | None found |
| Asset lifecycle | Full: purchase → assign → return → repair → lost/found → dump, immutable timeline | Full | Full | Full | Full |
| Procurement | Partial: approval request, quotation/PO emails, invoice-to-asset import; no PO record or goods receipt | None | Full: PO cycle with multi-level approval, contracts | Full: purchase orders (Pro) | Verify |
| Asset assignment | Full: employee and team assignment, accessory checklist | Full: checkout with EULA acceptance | Full | Full | Full |
| Returns | **Full: checklist + mandatory photo proof with checksums and before/after comparison** | Full: check-in | Full | Full | Full |
| Repair management | Full: repair tickets, cost, vendor email with reminders | Partial: maintenance records (verify) | Full | Partial (via tickets) | Full: service history |
| Vendor management | Full: vendors, repair/sales contacts, email history | Partial: suppliers | Full | Full | Partial |
| Approval workflows | **Full: configurable chains by type and amount, reminders, escalation, self-approval guard, disposal blocked without approval** | None | Full: multi-level with spending limits | Partial: approvals on service requests and POs | Partial: configurable approvals |
| Audit trail | **Full: every change with who/when/old→new/reason, append-only in the database, Excel export** | Partial: activity log, audits | Full: audit log incl. asset actions (2025) | Verify | Full: time-stamped history |
| QR / barcode | None | Full: QR labels, scanner support | Full: barcode/QR/RFID import; QR audit on roadmap | Full: mobile scanner | Full: labels and scanning |
| Mobile support | Partial: responsive web, camera capture for condition photos | Partial: mobile-friendly web | Full: iOS/Android app | Full: iOS/Android app | Full: iOS/Android, offline |
| Asset discovery | None | None (manual / API) | Full: agent and network scans | Full: probe, agent, AD | Partial: auto discovery announced Nov 2026 (verify) |
| Location tracking | Partial: location field kept in step with the holder; live tracking on hold (item 2) | Partial: locations | Partial: site/location | Partial | Partial: GPS at scan time only |
| CMDB | None | None | Full: CI relationships, CMDB API | Full | None found |
| Integrations | Partial: SMTP; TasQBerry connector built but not live (TasQBerry has no webhook yet) | Partial: LDAP/AD, Slack/Teams | Full: ServiceDesk Plus, AD, etc. | Full: marketplace | Full: Intune, Jamf, Entra ID, ServiceNow, QuickBooks |
| API and webhooks | Partial: internal REST API (JWT); signed inbound webhook for TasQBerry; no public API keys or outbound webhooks | Full: REST API; webhooks (verify) | Full: REST API (V3 on roadmap) | Full | Full: API, webhooks, SFTP |
| Notifications | Partial: email for vendors, approvals, failures; no in-app/Slack | Partial: email, Slack/Teams | Full | Full | Full |
| Reporting | Partial: 6 operational reports (CSV/XLSX/PDF), AI spend, audit export; no custom or scheduled reports | Partial | Full | Full | Full: scheduled, configurable |
| Security | Partial: lockout, idle timeout, token revocation, server-side permissions; **no 2FA, no SSO** | Full: TOTP 2FA, SAML, LDAP | Full: SAML, 2FA | Full | Partial: Google Workspace SSO |
| User roles | Full: per-module none/read/write, view-only presets | Full | Full | Full | Full |
| Automation | Partial: health job, email retries/reminders, approval escalation | Partial | Full | Full: Workflow Automator | Full: no-code automations |
| AI capabilities | Partial: invoice reading (rule-based; AI provider slot, off until approved) | None | Verify | Partial: Freddy AI (mostly service desk) | Partial: Ursa AI search, AI inspection review |
| SaaS readiness | Partial: new tables carry `organization_id`; no tenant isolation, billing or self-signup | Full: hosted and self-hosted | Full: cloud edition | Full: SaaS | Full: SaaS |

## Opportunities

### 1. What competitors offer that we lack

1. **QR / barcode labels and scanning** — every competitor has it. It is also the cheapest route to the location tracking that item 2 asked about (option B in the feasibility study).
2. **Two-factor authentication and SSO (SAML / Google / Entra ID)** — expected by any customer before a SaaS sign-up.
3. **Asset discovery** (agent or network scan) — AssetExplorer and Freshservice; reduces manual entry for laptops.
4. **Public API with API keys and outbound webhooks** — needed for customers to integrate without our help.
5. **Native mobile app or an installable mobile web app** with offline audits (Asset Panda, AssetExplorer, Freshservice).
6. **Scheduled and custom reports** (Asset Panda, AssetExplorer).
7. **Purchase order record and goods receipt** (AssetExplorer, Freshservice).

### 2. What we have but should improve

1. **Procurement**: link approval → quotation → PO → invoice import into one record with a PO number.
2. **Notifications**: add an in-app notification list and an optional Slack/Teams channel.
3. **Licence compliance**: compare allocations with what is actually installed (needs discovery or an MDM feed).
4. **TasQBerry integration**: finish once TasQBerry exposes its webhook and status endpoint (see `TASQBERRY_INTEGRATION_GUIDE.md`).
5. **Invoice reading**: decide the AI provider (cloud vs local) and add OCR for scanned invoices.

### 3. Where we are ahead

1. **AI spend monitoring** as its own view-only dashboard for Accounts and Marketing — none of the four has this as a first-class feature.
2. **Photo proof of condition** with checksums and before/after comparison, enforced by the server on returns and repair dispatch.
3. **Audit trail enforced by the database** (append-only triggers), with the reason recorded for sensitive edits.
4. **Approval chains tied to asset actions** — disposal is impossible without an approved request.
5. **Invoice-to-asset with human approval**, one asset per serial, duplicate invoice and serial checks.

### 4. Features that could differentiate the product

1. "Asset passport": one shareable page per asset combining condition photos, repairs, costs, approvals and audit history (useful for resale, insurance and audits).
2. AI spend governance: alerts for new AI tools, unused seats and renewal price changes, sent to Accounts automatically.
3. Vendor scorecards from the data we already hold: repair turnaround, reply times, cost per repair.
4. Ticket-system connector framework (TasQBerry first, then Freshdesk/Jira Service Management) using the same signed-webhook design.

### 5. Not needed for the immediate roadmap

- Full CMDB with service-dependency mapping (an ITSM feature, not core to our users today).
- Continuous GPS / RFID tracking (item 2 study recommends QR first; GPS only for vehicles or field kit).
- Telematics, fleet and facility-maintenance modules (Asset Panda's broader EAM scope).

## Prioritised roadmap

| Priority | Item | Why |
|---|---|---|
| **Must have** | Two-factor authentication; SSO (Google / Microsoft) | Security baseline for SaaS and enterprise buyers |
| **Must have** | QR labels + mobile-web scan to open, audit and check out an asset | Table stakes; also the first step of location tracking |
| **Must have** | Go live with approvals, condition photos and vendor email on production (configure approvers, SMTP, rules) | Built and tested, value only once configured |
| **Should have** | PO record linking approval → quotation → PO → invoice import | Closes the procurement gap |
| **Should have** | Scheduled email reports and saved custom reports | Expected by managers and Accounts |
| **Should have** | Public API keys and outbound webhooks | Integrations without custom work |
| **Should have** | OCR for scanned invoices; approved AI provider for invoice reading | Raises invoice import accuracy |
| **Differentiating** | AI spend governance alerts; asset passport; vendor scorecards | Strengths no competitor emphasises |
| **Future enterprise** | Tenant isolation, billing, self-signup (SaaS); discovery agent / MDM integration; CMDB-lite | Required for SaaS scale, not for the current company rollout |

## Sources

- Snipe-IT: [Product features](https://snipeitapp.com/product), [Home](https://snipeitapp.com/), [FAQ](https://snipeitapp.com/faq), [Security](https://snipeitapp.com/security), [GitHub](https://github.com/grokability/snipe-it), [third-party webhook receiver (not official)](https://github.com/TheCodeboy12/snipe-it-webhook-receiver)
- ManageEngine AssetExplorer: [Product](https://www.manageengine.com/products/asset-explorer/), [Software asset management](https://www.manageengine.com/products/asset-explorer/software-asset-management.html), [Lifecycle](https://www.manageengine.com/products/asset-explorer/it-asset-life-cycle-management.html), [Release notes](https://www.manageengine.com/products/asset-explorer/sp-readme.html), [Cloud what's new](https://www.manageengine.com/products/asset-explorer/cloud/whats-new.html), [Mobile app](https://www.manageengine.com/products/asset-explorer/mobile-app.html), [Security specifications](https://www.manageengine.com/products/asset-explorer/security-specifications.html), [Roadmap](https://www.manageengine.com/products/asset-explorer/roadmap.html), [On-premises vs Cloud](https://www.manageengine.com/products/asset-explorer/on-premises-vs-cloud.html)
- Freshservice: [IT asset management](https://www.freshworks.com/freshservice/it-asset-management/), [Features](https://www.freshworks.com/freshservice/features/), [Purchase orders](https://www.freshworks.com/freshservice/it-asset-management/purchase-order-management/), [ITAM pricing](https://www.freshworks.com/freshservice/itam/pricing/), [What is Freshservice ITAM](https://support.freshservice.com/support/solutions/articles/50000011872-what-is-freshservice-it-asset-management), [Mobile scanning](https://support.freshservice.com/support/solutions/articles/207729-using-the-freshservice-mobile-app-to-scan-barcodes-and-qr-codes), [CMDB](https://support.freshservice.com/support/solutions/articles/233758-introduction-to-configuration-management-database-cmdb-)
- Asset Panda: [Technology](https://www.assetpanda.com/our-technology/), [FAQ](https://www.assetpanda.com/faq/), [Asset management](https://www.assetpanda.com/solutions/asset-management/), [Barcode tracking](https://www.assetpanda.com/solutions/barcode-tracking/), [Asset intelligence platform](https://www.assetpanda.com/asset-intelligence-platform/), [Audit help](https://help.assetpanda.com/Audit.html), [Google Workspace integration](https://www.assetpanda.com/pressroom/asset-tracking-integration-g-suite/)
