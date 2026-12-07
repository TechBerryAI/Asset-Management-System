# Rollback guide (this release)

> **Update 3 December 2026 (plan item 6, invoice PDF import).** The Alembic head is now `a9d4b7e1c3f5` (four nullable columns on `invoice_imports`: `due_date`, `cgst`, `sgst`, `igst`; additive, idempotent; the downgrade refuses while any import holds a value there). It has been run only on local scratch databases and is **not applied to the company database**, which is still at `d4f6a8c0e2b5`: apply `e6b8c0d2f4a7`, `f7a3c1e9b5d2` and `a9d4b7e1c3f5` in that order, with `alembic upgrade head`, before the new code starts. Where the text below says the head is `f7a3c1e9b5d2`, read `a9d4b7e1c3f5`.

> **Update 2 December 2026 (plan items 9 and 3).** The Alembic head is now `f7a3c1e9b5d2` (the approval rules, the failed-email alert and the AI spend usage ledger were finished after this document was written). The company database is at `d4f6a8c0e2b5`; two revisions are **not applied there yet**, in this order: `e6b8c0d2f4a7` (who sent each email, so a failed vendor email is reported to that person only) and `f7a3c1e9b5d2` (one new table, `software_usage_entries`, the monthly usage of usage-based software plans that AI spend reads). Revisions after `e1b5c9d3f7a2`: `a9c3e5f7b1d4` departments, `b7d4f6a8c2e1` IT Admin department and designations, `c3e5a7b9d1f4` quotations and orders, `d4f6a8c0e2b5` company holidays (applied, now unused), `e6b8c0d2f4a7` email sender and alert guard, `f7a3c1e9b5d2` monthly usage of usage-based software plans. All are additive. See [`APPROVAL_WORKFLOW_GUIDE.md`](APPROVAL_WORKFLOW_GUIDE.md) for the steps, including the new `APP_BASE_URL` setting. Where this document says the head is `e1b5c9d3f7a2`, read `f7a3c1e9b5d2`.

Pick the case that matches what went wrong.

The backup taken right before the production migration (26 Nov 2026, 16:47) is `C:\Users\DELL\Desktop\asset_tracking_2026-11-26_16-47-30_pre-migration.dump` on the development PC. Copy it to the VM's `backend/backups` if case C is ever needed there.

**If the old code on the VM has to restart before this release is deployed:** it will refuse to start, because the database is already at `e1b5c9d3f7a2`. Deploy this release, or use case B to go back to `c7e4a9b2f1d8`. Case B works only while the new tables hold nothing but the copied history. Any save made through the new code (for example the development app pointed at the company database) writes audit records, and after that the audit revision refuses to downgrade.

## A. `alembic upgrade head` failed part-way

PostgreSQL runs each revision in its own transaction, so the failed revision left nothing behind; earlier revisions in the run are applied.

1. Read the error. Messages from this release start with "Cannot apply <revision>: …" and name the table or column.
2. Do **not** stamp a revision by hand.
3. Either fix the cause and run `alembic upgrade head` again, or go back fully with case C.
4. Do not start the new code until `alembic current` prints `e1b5c9d3f7a2 (head)`.

## B. Migration succeeded but the new release misbehaves, before anyone used the new features

The new tables are still empty (apart from the copied legacy history), so the downgrade is allowed:

```bash
# stop the app
cd backend
.venv/bin/alembic downgrade c7e4a9b2f1d8
.venv/bin/alembic current            # c7e4a9b2f1d8
git checkout <previous release tag or commit>   # the code that matches c7e4a9b2f1d8
.venv/bin/pip install -r requirements.txt
# start the app
```

The audit-trail revision drops `audit_log` only while it holds nothing but the legacy copy; any revision refuses to downgrade once its tables hold real data (audit records, photos, emails, approvals, tickets, invoices, vendor email settings).

## C. The release was used (new data exists) and must be withdrawn

A downgrade would delete evidence, so it refuses. Restore the backup taken at the start of the window instead:

```bash
# stop the app
createdb -h <db host> -U postgres asset_tracking_restored
pg_restore -h <db host> -U postgres -d asset_tracking_restored --no-owner backups/<pre-upgrade>.dump
# point backend/.env DB_NAME at asset_tracking_restored (or rename databases during the window)
git checkout <previous release>
# start the app
```

Anything entered after the backup (new assignments, returns, photos, approvals) is not in that backup. Export what is needed from the new database first (Audit log → Export to Excel; Reports) and re-enter it.

## D. Only one feature is the problem

Most new rules can be relaxed without a rollback:

| Problem | Switch |
|---|---|
| Staff cannot attach photos yet | Settings → Asset policies (signed in as an IT Admin): untick "Required" |
| Dump blocked while approvers are not set up | Settings → Approval rules: untick "Dump needs an approved disposal request" |
| Vendor emails or reminders not wanted yet | leave `SMTP_PASSWORD` empty (emails stay queued) or untick templates in the Email panel |
| TasQBerry | leave the integration switched off |

Each change is itself recorded in the audit trail.
