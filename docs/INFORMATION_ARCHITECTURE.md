# Information architecture (where each feature lives)

Rule used: a sidebar entry exists only for an area people open on purpose. A feature that is part of a task lives inside that task. The menu definition is `frontend/src/navigation.ts` (tested in `navigation.test.ts`).

## Sidebar

```text
Dashboard
INVENTORY
  Assets        – list · Add asset (enter details | from an invoice PDF) · Invoice imports · asset page
  Software      – Subscriptions | AI spend
LIFECYCLE
  Assignments
  Returns       – condition check with photos inside the return form
  Repairs       – photos inside dispatch · Email vendor · email history per repair
  Tickets       – asset issues from TasQBerry or raised here
DIRECTORY
  Employees
  Vendors       – Email vendors (quotation request) · vendor page with email history
OVERSIGHT
  Approvals     – Waiting for me (count badge) · My requests · All requests
  Reports
  Audit log     – only for people with Audit access
Settings        – Profile · Users · Approval rules · Asset policies · Email · Integrations (last five: Admin only)
```

Before this change the sidebar had 15 flat entries, including **Invoice import** and **AI spend** as their own areas, and Settings had one long Workspace page.

## Feature map

| Feature | Where it is | Why there | Sidebar entry |
|---|---|---|---|
| Invoice import (item 6) | **Assets → Add asset → From an invoice PDF**, then the review screen `/assets/invoices/:id`, then **Register N assets**. All past imports: `/assets/invoices`. The asset type chosen on Add asset fills units the invoice does not classify. Each registered asset's page links back to its invoice (Attachments → Registered from invoice → View invoice). | It is a way of registering assets, not a separate job. One upload control (`InvoiceUploadButton`) is used everywhere. | Removed |
| AI spend (item 4) | **Software → AI spend** tab | It is built from software subscriptions. Accounts and Marketing see the same tab with read-only access; with only AI spend access the Software entry opens straight on it. | Removed |
| Approvals (item 9) | **Asset page and ticket page have no approval buttons** (changed 1 December 2026): IT replaces or disposes of an asset directly, and a replacement needs no approval. The asset's **Requests and tickets** panel shows each request's stage, approvers, due date and any rejection reason. The central **Approvals** inbox is where Procurement requests are raised and where approvers decide. | Requests start from the thing they are about; approvers need one inbox. | Kept (inbox) |
| Tickets / TasQBerry (item 1) | **Tickets** (the queue). The asset page lists that asset's tickets. TasQBerry connection: **Settings → Integrations** (linked from Tickets for Admins). | Issues are a daily queue; the connection is configuration. | Kept |
| Photo evidence (item 5) | Inside **Return**, **Repair dispatch** and **Dump** forms; **Condition checks** panel and comparison on the asset page. Rules: **Settings → Asset policies**. | Photos belong to the hand-over that needs them. | Never had one |
| Vendor email (item 3) | **Repairs → Email vendor** and email history; **Vendors → Email vendors** (quotation request); vendor page email history. SMTP, templates, outbox: **Settings → Email**. | Mail is part of repair and purchase work. | Never had one |
| Audit trail (item 8) | **Asset page → Asset history → Audit trail** (per asset); **Audit log** (whole system, Audit access only). | Context where it is needed, plus one investigation screen. | Kept (restricted) |
| Market benchmarking (item 7) | `docs/MARKET_BENCHMARKING.md` only | Planning reference, not daily work. | None |
| Real-time location (item 2) | Not built (on hold) | — | — |

## Old addresses

`/ai-spend` → `/software/ai-spend`, `/invoices` → `/assets/invoices`, `/invoices/:id` → `/assets/invoices/:id`. Settings sections have their own address (`/settings?tab=email`, `approvals`, `policies`, `integrations`).

## API additions (backward compatible)

- `GET /api/approvals?asset_id=` and `GET /api/tickets?asset_id=` – the asset page's Requests and tickets panel.
- `POST /api/invoice-imports` accepts an optional `asset_type_id` form field.
- `GET /api/assets/{id}` returns `source_invoice` (import id, reference, invoice number, date, vendor) for assets registered from an invoice; the PDF is `GET /api/invoice-imports/{id}/file` (Invoices read).

## Permissions

Unchanged on the server. The menu shows an entry when the person can read any module inside it. Settings configuration tabs are Admin-only (and the server refuses non-Admins). People without Approvals access still see, on the asset page, the requests they raised themselves.
