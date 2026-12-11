# Database migrations

Two mechanisms exist, and they are not interchangeable.

## Fresh empty database

`backend/schema.sql` is the snapshot for a database with no tables. It does not write `alembic_version`. Apply it once:

```bash
psql -U postgres -d asset_tracking -f backend/schema.sql
```

Do not then run Alembic from the base revision on that database.

## Existing database

`alembic upgrade head`, run from `backend`, is the only supported upgrade. Startup reads `alembic_version` inside `BEGIN READ ONLY` when `APP_ENV=production` and stops if it is not the single head shipped with this release. Startup does not upgrade, stamp, or downgrade.

Do not rename, reorder, squash, or regenerate files in `backend/alembic/versions/`. Do not apply `schema.sql` again.

## Startup SQL

When the core tables already exist, and the process is allowed to maintain that database, `backend/app/schema_upgrade.py` runs these idempotent files from `backend/sql/`:

| File | Purpose |
| --- | --- |
| `add_warranty_attachments.sql` | Warranty columns and attachment storage |
| `allow_asset_delete.sql` | Lets a mistaken asset be deleted with its history |
| `default_useful_life.sql` | One-time useful-life defaults, guarded by `data_patches` |
| `default_useful_life_v2.sql` | Further one-time defaults for types still empty after v1 |
| `health_tracking.sql` | Health columns and history |
| `repair_cancellation.sql` | Allows `REPAIR_CANCELLED` history values |
| `user_token_version.sql` | `users.token_version` so old sessions die after a password change |

A development process pointed at the company database does not run these patches.

## Scripts startup does not run

| File | Purpose |
| --- | --- |
| `add_asset_lifecycle.sql` | Superseded by Alembic revision `e8c1a4f2b7d9`. Tests and that revision still refer to it. Do not put it back in `PATCH_FILES`. |
| `add_team_assignments.sql` | Manual one-time patch. It drops and recreates reporting views, so it is not a startup patch. |

Do not execute either file as part of a routine deploy. Run `add_team_assignments.sql` only when an operator has confirmed that this database still needs that one-time change.

## Software domain revision

Revision `c7e4a9b2f1d8` (`software_domain`) adds the software tables, triggers, and indexes. It is additive: it creates only `software_*` objects and does not alter hardware tables.

- Upgrade from `b5d2e8f1a3c6` to `c7e4a9b2f1d8` with `alembic upgrade head` from `backend`. If a software table already exists, the revision checks the expected columns and aborts on a mismatch instead of treating existence as success.
- Downgrade from `c7e4a9b2f1d8` to `b5d2e8f1a3c6` drops every software table, trigger, and index. **That deletes all software data** (products, subscriptions, allocations, renewal terms, cost changes, history, attachments). It is not a data-preserving rollback. Hardware tables are not touched.
- Deployment order: back up the database, stop the app, run `alembic upgrade head`, then start. Production startup still refuses to run Alembic itself and requires `alembic_version` to be exactly the head shipped with the release. That head is `a9d4b7e1c3f5` (confirmed from `backend/alembic/versions` on 11 Dec 2026). `d4f6a8c0e2b5` was the head on 1 Dec 2026 and is only the previously recorded company revision; it is not a verified current revision. See "Current head" below.
- Rollback: stop the app, run `alembic downgrade b5d2e8f1a3c6`, accept the loss of software rows, then start the previous release.

## Revision check

Production startup calls `ensure_production_database_revision` before patches, seed, and health synchronization. A failed `alembic upgrade head` leaves the failed revision unapplied. Fix the data named in the error and run the upgrade again. Do not stamp a revision by hand. Take a backup first.

## Plan items 8, 4, 5, 3, 9, 1, 6 (revisions `d1a7e3c5b9f2` → `e1b5c9d3f7a2`)

Seven additive revisions follow `c7e4a9b2f1d8`: audit trail, AI spend fields, files and inspections, vendor emails, approvals, asset tickets and integration events, invoice imports. On 26 Nov 2026 the head was **`e1b5c9d3f7a2`**. That is historical. The head now is `a9d4b7e1c3f5` (see "Current head"). What each of these seven creates, the protections it adds, the rehearsal on a restored production copy and the downgrade rules are in [`DATABASE_MIGRATION_GUIDE.md`](DATABASE_MIGRATION_GUIDE.md); the window procedure is in [`PRODUCTION_DEPLOYMENT_GUIDE.md`](PRODUCTION_DEPLOYMENT_GUIDE.md) and [`ROLLBACK_GUIDE.md`](ROLLBACK_GUIDE.md).

## Plan item 9 follow-up revisions (`a9c3e5f7b1d4` → `f7a3c1e9b5d2`)

Six more additive revisions follow `e1b5c9d3f7a2`. On 2 Dec 2026 the head was **`f7a3c1e9b5d2`**. That is historical. One further revision, `a9d4b7e1c3f5`, follows it. The head now is `a9d4b7e1c3f5`.

| Revision | Adds | Downgrade |
| --- | --- | --- |
| `a9c3e5f7b1d4` | `users.department`; department columns on approval rules, requests and steps | Drops those columns |
| `b7d4f6a8c2e1` | Allows the IT Admin department in the department checks; adds `users.designation` and `approval_steps.approver_designation` | Drops those columns |
| `c3e5a7b9d1f4` | Table `approval_quotations`; order and quotation columns on `approval_requests` | Drops them: **deletes all recorded quotations and order details** |
| `d4f6a8c0e2b5` | Table `company_holidays` (date, name, who added it). **Unused**: the holiday calendar was removed from the approval rules on 1 Dec 2026, the table stays so the history matches the database | Drops the table |
| `e6b8c0d2f4a7` | `email_outbox.created_by_user_id` (the sender, FK to users, cleared if the account is deleted) and `email_outbox.failure_alerted_at`; old emails are matched to their sender by address | Drops those two columns |
| `f7a3c1e9b5d2` | Table `software_usage_entries` (one row per usage-based plan per month: amount, currency, note, who recorded it) with a unique key on plan + month, checks that the amount is not negative and the period is the first of a month, and a cascade from the plan. Idempotent | Drops the table, and **refuses** while it holds rows (a usage figure is a financial record): export or remove the rows first |

State recorded on 1 December 2026, and **not re-read since**: the company database was at `d4f6a8c0e2b5`, which was the head that day. That record is not a verified current revision. The revision creates one empty table and changes nothing else. The application does not read the table. Check `alembic current` on the company database before any migration is planned or run.

## Plan item 6 follow-up revision (`a9d4b7e1c3f5`)

One more additive revision follows `f7a3c1e9b5d2`. The single head, confirmed from the migration scripts on 11 December 2026, is **`a9d4b7e1c3f5`**.

| Revision | Adds | Downgrade |
| --- | --- | --- |
| `a9d4b7e1c3f5` | Four nullable columns on `invoice_imports`: `due_date` (date) and `cgst`, `sgst`, `igst` (numeric 14,2), so the tax lines and due date read from an invoice are saved as fields and no longer only inside the `extracted` JSON. Each column is added only if missing, so it can be applied twice or on a database built from `schema.sql`. Existing imports keep NULL | Drops the four columns, and **refuses** while any import holds a value in them (it would delete what a reviewer confirmed or corrected) |

Recorded on 3 December 2026, and **not re-verified**: `a9d4b7e1c3f5` was **not applied** to the company database, last recorded at `d4f6a8c0e2b5`; `e6b8c0d2f4a7` and `f7a3c1e9b5d2` were also recorded as waiting. It was run only on local scratch databases (upgrade, upgrade again, downgrade with and without data: `test_invoice_tax_migration.py`). Do not plan or run the upgrade until `alembic current` has been read. If that current revision is still `d4f6a8c0e2b5`, `alembic upgrade head` from `backend` applies the three pending revisions in order and stops at `a9d4b7e1c3f5`. If `alembic current` shows anything else, stop and re-plan.

The approval rule columns `min_amount`, `max_amount` and `department` (on `approval_rules`) and `approver_department`, `approver_designation`, `backup_user_ids`, `escalated_at` (on `approval_steps`) still exist in the database but are no longer used: approval does not depend on the amount or department, and every named approver is equal. Saving rules writes NULL or empty values there. They are left in place so no migration has to remove data.

Recorded on 2 December 2026, and **not re-verified**: `e6b8c0d2f4a7` was **not applied** to the company database (then recorded at `d4f6a8c0e2b5`). It adds two nullable columns and fills `created_by_user_id` on existing outbox rows by matching the sender's email, then marks rows that had already failed so they are not alerted later. The outbox was recorded as empty that day, so those updates would have touched no rows; that emptiness has not been re-checked. Production startup refuses to run while the revision is behind the shipped head.

Recorded on 2 December 2026, and **not re-verified**: `f7a3c1e9b5d2` was **not applied** either. On that date the code head was `f7a3c1e9b5d2`, so the company database was described as two revisions behind. The code head is now `a9d4b7e1c3f5`, so the previously recorded gap is three revisions: `d4f6a8c0e2b5` → `e6b8c0d2f4a7` → `f7a3c1e9b5d2` → `a9d4b7e1c3f5`. `f7a3c1e9b5d2` only creates one new, empty table. It was only run on a local scratch database. Confirm `alembic current` before applying it.

## Current head (11 December 2026)

`backend/alembic/versions` is one linear chain of 29 revisions. There is one head: **`a9d4b7e1c3f5`**. No revision was added for Task 8.

From the previously recorded company revision, the pending sequence is:

`d4f6a8c0e2b5` → `e6b8c0d2f4a7` → `f7a3c1e9b5d2` → `a9d4b7e1c3f5`

`d4f6a8c0e2b5` is the revision recorded on 1 December 2026. It has not been re-read. It is not a verified current production revision. Read `alembic current` on the company database before a migration is planned or executed. If the result is not `d4f6a8c0e2b5`, stop. Do not assume the three revisions above are the pending set until that check is done.
