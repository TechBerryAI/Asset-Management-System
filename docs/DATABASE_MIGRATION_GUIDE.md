# Database migration guide (plan items 8, 4, 5, 3, 9, 1, 6)

> **Update 3 December 2026 (plan item 6, invoice PDF import).** The Alembic head is now `a9d4b7e1c3f5` (four nullable columns on `invoice_imports`: `due_date`, `cgst`, `sgst`, `igst`; additive, idempotent; the downgrade refuses while any import holds a value there). It has been run only on local scratch databases and is **not applied to the company database**, which is still at `d4f6a8c0e2b5`: apply `e6b8c0d2f4a7`, `f7a3c1e9b5d2` and `a9d4b7e1c3f5` in that order, with `alembic upgrade head`, before the new code starts. Where the text below says the head is `f7a3c1e9b5d2`, read `a9d4b7e1c3f5`.

> **Update 2 December 2026 (plan items 9 and 3).** The Alembic head is now `f7a3c1e9b5d2` (the approval rules, the failed-email alert and the AI spend usage ledger were finished after this document was written). The company database is at `d4f6a8c0e2b5`; two revisions are **not applied there yet**, in this order: `e6b8c0d2f4a7` (who sent each email, so a failed vendor email is reported to that person only) and `f7a3c1e9b5d2` (one new table, `software_usage_entries`, the monthly usage of usage-based software plans that AI spend reads). Revisions after `e1b5c9d3f7a2`: `a9c3e5f7b1d4` departments, `b7d4f6a8c2e1` IT Admin department and designations, `c3e5a7b9d1f4` quotations and orders, `d4f6a8c0e2b5` company holidays (applied, now unused), `e6b8c0d2f4a7` email sender and alert guard, `f7a3c1e9b5d2` monthly usage of usage-based software plans. All are additive. See [`APPROVAL_WORKFLOW_GUIDE.md`](APPROVAL_WORKFLOW_GUIDE.md) for the steps, including the new `APP_BASE_URL` setting. Where this document says the head is `e1b5c9d3f7a2`, read `f7a3c1e9b5d2`.

Seven new Alembic revisions take an existing database from `c7e4a9b2f1d8` (software domain, the revision production is on today) to the new head **`e1b5c9d3f7a2`**. Every one is **additive**: it creates new tables, adds nullable columns, or creates indexes and triggers. None changes or deletes an existing row, except that revision `d1a7e3c5b9f2` *copies* the existing asset and software history into the new audit trail.

| Order | Revision | Plan item | What it does | Touches existing tables? |
|---|---|---|---|---|
| 1 | `d1a7e3c5b9f2` | 8 Audit trail | `audit_log` + append-only triggers + indexes; copies every `asset_history` and `software_history` row in once (`source='legacy'`, `legacy_ref` unique) | Reads only |
| 2 | `e2b8f4d6a1c3` | 4 AI spend | `software_subscriptions.cost_owner_department`, `onboarded_on` (nullable) + index | Adds 2 empty columns |
| 3 | `f3c9a5e7b2d4` | 5 Photo proof | `files`, `asset_inspections`, `app_settings` + guard triggers | No |
| 4 | `a5d1c7e9f3b6` | 3 Vendor email | `vendors.repair_email`, `sales_email`, `cc_emails`, `expected_reply_days` (nullable); `email_templates`, `email_outbox` | Adds 4 empty columns |
| 5 | `b6e2d8f4a7c1` | 9 Approvals | `approval_rules`, `approval_requests`, `approval_steps` | No |
| 6 | `c8f4a2e6b9d3` | 1 TasQBerry | `asset_tickets`, `asset_ticket_comments`, `integration_events` | No |
| 7 | `e1b5c9d3f7a2` | 6 Invoice import | `invoice_imports`, `invoice_import_items` | No |

Each revision checks its prerequisites and stops with "Cannot apply … The revision was not changed" if a table it creates already exists or a column has an unexpected type. PostgreSQL runs each revision in one transaction, so a failure leaves that revision unapplied.

New tables that may later be split per organisation for SaaS carry a nullable `organization_id` (empty today).

## Protections created

- `audit_log`: triggers `trg_audit_log_no_update`, `trg_audit_log_no_delete` refuse UPDATE and DELETE.
- `files`: `trg_files_guard` refuses changing stored bytes/checksum/key, and deleting inspection photos.
- `asset_inspections`: `trg_asset_inspections_guard` refuses deletes and edits; the only allowed change is linking a new check to the return/repair that used it, once.
- Unique keys: one TasQBerry ticket per external id; one inbound integration event per event id; one approval step per round and number; an invoice can become assets only once per vendor.

## Rehearsal performed on 26 November 2026

On a local restore of today's production backup (`asset_tracking_2026-11-26_10-59-12.dump`, PostgreSQL 17.10 dump restored into PostgreSQL 18 on 127.0.0.1):

- `alembic upgrade head` ran all seven revisions without error → `e1b5c9d3f7a2`.
- Existing rows unchanged: 261 assets, 673 asset history, 77 employees, 1 vendor, 1 user, 86 assignments, 5 repairs.
- 673 legacy history rows copied into `audit_log` (62 linked to a user account); no other audit rows.
- Guard triggers present; an UPDATE on `audit_log` was refused.
- The production startup guard accepted the revision, and the API started in `APP_ENV=production` mode against the copy (startup patches, seed and health sync ran) and answered `/api/health` = ok.

The temporary copy was dropped afterwards.

## Production run (26 Nov 2026, 16:50)

1. A fresh backup was taken first: `C:\Users\DELL\Desktop\asset_tracking_2026-11-26_16-47-30_pre-migration.dump`.
2. That backup was restored into a temporary local database and migrated there; every existing table's row count matched production. The temporary copy was then dropped.
3. All SQL statements were recorded during that rehearsal and reviewed. On existing tables they only add nullable columns (`vendors` ×4, `software_subscriptions` ×2) and copy history into the new `audit_log`. There is no DROP, DELETE, TRUNCATE, or UPDATE of existing rows.
4. Production was then upgraded with `PGOPTIONS='-c lock_timeout=10s -c statement_timeout=120s'`, so a held lock would stop the upgrade instead of blocking the live app. It ran in seconds and exited with 0.
5. Results:
   - Revision is `e1b5c9d3f7a2 (head)`.
   - Every existing table has the same row count as before (261 assets, 673 asset history, 77 employees, 1 vendor, 1 user).
   - `audit_log` has 673 copied rows, 62 of them linked to a user.
   - Guard triggers are in place, and the startup guard accepts the revision.

## Running it

From `backend` on the VM, after the backup:

```bash
.venv/bin/alembic current          # expect c7e4a9b2f1d8
.venv/bin/alembic upgrade head     # applies the seven revisions
.venv/bin/alembic current          # expect e1b5c9d3f7a2 (head)
```

Expected duration on the current 11 MB database: a few seconds. Locks: each revision takes short locks on the tables it alters (`software_subscriptions`, `vendors`) or creates; keep the app stopped during the upgrade anyway (production startup refuses a mismatched revision).

## Downgrade

Each revision's downgrade **refuses** while its new tables or columns hold data (audit records, photos, emails, approvals, tickets, invoices, vendor email settings), because dropping them would delete evidence. With no new data it drops only the objects it created. Use the backup restore in `ROLLBACK_GUIDE.md` rather than a downgrade once the new release has been used.

## Fresh installs

`backend/schema.sql` already contains every new table, column, index and trigger (verified by loading it into an empty PostgreSQL database and by `tests/integration/test_schema_consistency.py`). As before, `schema.sql` does not write `alembic_version`.
