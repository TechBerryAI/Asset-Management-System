# Production deployment guide (this release)

> **Update 3 December 2026 (plan item 6, invoice PDF import).** The Alembic head is now `a9d4b7e1c3f5` (four nullable columns on `invoice_imports`: `due_date`, `cgst`, `sgst`, `igst`; additive, idempotent; the downgrade refuses while any import holds a value there). It has been run only on local scratch databases and is **not applied to the company database**, which is still at `d4f6a8c0e2b5`: apply `e6b8c0d2f4a7`, `f7a3c1e9b5d2` and `a9d4b7e1c3f5` in that order, with `alembic upgrade head`, before the new code starts. Where the text below says the head is `f7a3c1e9b5d2`, read `a9d4b7e1c3f5`.

> **Update 2 December 2026 (plan items 9 and 3).** The Alembic head is now `f7a3c1e9b5d2` (the approval rules, the failed-email alert and the AI spend usage ledger were finished after this document was written). The company database is at `d4f6a8c0e2b5`; two revisions are **not applied there yet**, in this order: `e6b8c0d2f4a7` (who sent each email, so a failed vendor email is reported to that person only) and `f7a3c1e9b5d2` (one new table, `software_usage_entries`, the monthly usage of usage-based software plans that AI spend reads). Revisions after `e1b5c9d3f7a2`: `a9c3e5f7b1d4` departments, `b7d4f6a8c2e1` IT Admin department and designations, `c3e5a7b9d1f4` quotations and orders, `d4f6a8c0e2b5` company holidays (applied, now unused), `e6b8c0d2f4a7` email sender and alert guard, `f7a3c1e9b5d2` monthly usage of usage-based software plans. All are additive. See [`APPROVAL_WORKFLOW_GUIDE.md`](APPROVAL_WORKFLOW_GUIDE.md) for the steps, including the new `APP_BASE_URL` setting. Where this document says the head is `e1b5c9d3f7a2`, read `f7a3c1e9b5d2`.

**Current state (26 Nov 2026, 16:50):** production database `asset_tracking` on 192.168.1.160 **has been migrated** to `e1b5c9d3f7a2 (head)`, at the user's request, from the development PC. Before it ran:

- a fresh backup was taken: `C:\Users\DELL\Desktop\asset_tracking_2026-11-26_16-47-30_pre-migration.dump` (keep it until the release is settled);
- that backup was restored into a temporary local database, migrated there, and checked;
- production row counts were confirmed unchanged since the backup, and no other session held locks.

After it ran, every existing table had the same row count as before. The 673 history rows were copied into `audit_log`, the audit triggers are in place, and the startup guard accepts the revision.

The new code is still **uncommitted** on branch `Radheshyam` and is **not yet on the VM**. The old code keeps running against the migrated database: the changes only add tables and nullable columns. But the old code **will refuse to start** the next time it restarts, so deploy this release before any restart. In the window below, **skip step 4**: the database is already at head, and `alembic upgrade head` does nothing.

## Why the migration and the code go out together

Production startup (`APP_ENV=production`) refuses to start unless `alembic_version` equals the head shipped with the code it is running. So:

- Migrating the database first and restarting the **old** code → the old app refuses to start.
- Deploying the **new** code first without migrating → the new app refuses to start.

Do both in one maintenance window, in the order below. Expected downtime: about 10–15 minutes (most of it the backup, dependency install and checks; the migration itself takes seconds).

## Before the window

1. Commit and push this work; merge it through your normal review into the branch the VM deploys from.
2. Decide and gather the inputs (they are configuration, not code, and can be set after go-live too):
   - SMTP account and `SMTP_PASSWORD` for vendor emails; sender address; IT admin email (escalations).
   - Approval chains: who approves each step, amounts, backups. Until saved, the built-in example chains apply with "any Admin" as approver.
   - Condition-check rules (photo counts per step) — defaults: return and repair dispatch require 3 photos for laptops/desktops, 1 for other tracked items.
   - Names of Accounts and Marketing view-only users.
3. Tell users the app will be unavailable for the window.

## In the window (on the VM, from the repository root)

```bash
# 1. Stop the app
sudo systemctl stop <asset-management service>      # or stop `node start-vm.js`

# 2. Fresh backup, then check it is readable
cd backend
.venv/bin/python -m app.backup
pg_restore --list backups/<newest>.dump | head        # must list tables without error

# 3. Get the release and its dependencies
cd ..
git pull                                               # the reviewed branch
backend/.venv/bin/pip install -r backend/requirements.txt   # adds pypdf==5.1.0

# 4. Migrate
cd backend
.venv/bin/alembic current                              # c7e4a9b2f1d8 before migrating; already e1b5c9d3f7a2 since 26 Nov 16:50
.venv/bin/alembic upgrade head                         # does nothing when already at head
.venv/bin/alembic current                              # must print e1b5c9d3f7a2 (head)

# 5. Start
cd ..
node start-vm.js                                       # or start the service
```

Startup log must show `[startup] Database revision e1b5c9d3f7a2 matches this release.`

## Check after starting

1. `http://<vm>:5173/api/health` → `{"status":"ok","database":"up"}`.
2. Sign in as an Admin. Open Assets, an asset → **Asset history → Audit trail** shows the earlier history (source "Earlier history").
3. Assign and return a test-free real workflow only if one is due; otherwise open the Returns page and confirm the **Condition check with photos** box appears.
4. Settings → Approval rules, Asset policies, Email and Integrations tabs load.
5. Settings → Email → **Send test email** to an internal address once `SMTP_PASSWORD` is set.
6. Audit log page lists the startup activity; AI spend loads; Approvals, Tickets, Invoice import open.

## Configuration after go-live

- `backend/.env`: `SMTP_PASSWORD` (and host/user/from if not set in the Email panel). Leave `TASQBERRY_*` empty until the TasQBerry team is ready. `INVOICE_AI_PROVIDER=none`.
- **Disposal now needs approval**: Dump is refused until a disposal request is approved. If approvers are not decided yet, an Admin can switch this off temporarily (Settings → Approval rules → "Dump needs an approved disposal request").
- **Returns and repair dispatch now need photos** by default. Adjust the rules first if staff are not ready (Settings → Asset policies; only an Admin or an IT Admin account can change them). Photos and the "cannot provide photos" override are for the **IT Admin department only**; check that everyone who handles returns and repairs has department IT Admin (Settings → Accounts), because other users are told to ask an IT Admin.
- Email reminders/escalations and approval reminders run every minute / 30 minutes on the VM only. A development PC pointed at the company database never runs them (tested in `tests/unit/test_database_safety.py`).

## Backups

Photos and invoice PDFs are stored in PostgreSQL, so `python -m app.backup` covers them. Expect the database to grow with photos (about 200–400 KB per photo after resizing); review `BACKUP_KEEP` and disk space after the first month.

If anything fails, follow `ROLLBACK_GUIDE.md`.
