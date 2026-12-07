# Approval workflow guide (plan item 9)

Status: implemented and tested on local databases on 1 December 2026. Nothing from this guide has been deployed or configured on the company database. Everything below describes the code in this repository, not planned behaviour.

## The company process

```
IT Admin raises the purchase request
  -> asks the chosen vendors for quotations, records them, recommends one
  -> sends the request for approval
  -> OPERATIONS stage: Rahul Roshan, Nikhil Raut, Chetan Gore
  -> ACCOUNTS stage:   Manohar Naik, Vrinda Sawant
  -> IT Admin places the order (PO number, email to the chosen vendor)
  -> IT Admin marks it completed when the goods arrive
```

## Replacement needs no approval

Replacing an asset does not go through approval. IT replaces the item directly. If a new item has to be bought for it, IT raises a separate **Procurement** request, and that one follows the chain above. There is no Replacement chain, the Approval rules page does not offer one, and the server refuses to send a Replacement request (`A replacement needs no approval. Replace the item directly; to buy the new one, raise a Procurement request.`). Procurement is the only purchase approval workflow. The type name `REPLACEMENT` still exists in the database only so that old rows stay valid.

## The approval policy: the first person to respond wins

This is the only approval rule. It applies to every stage on its own.

- Every person named on a stage can approve, reject or send back **as soon as the stage opens**. Nobody waits for anybody else.
- The first successful action closes the stage. That person is recorded as the one who decided (name, date, time and comment).
- Everyone else gets a clear message, for example `Operations approval was already approved by Nikhil Raut`, and the request page refreshes so their buttons disappear. The API answers `409` for this case.
- If two people act at the same moment, exactly one action succeeds. The request row is locked in the database while a decision is made, so this does not depend on the browser. It is covered by tests that fire several decisions at once (approve, reject and send back together, and two Accounts approvers together). Each leaves one decision and one audit record.
- Rejecting needs a **reason**. Sending back needs **correction instructions**. Both are enforced by the API and the dialog.
- A requester never decides their own request unless an Admin switches `Allow approvers to act on requests they raised` on.

What does not exist, on purpose: waiting for a primary approver, backups that become eligible later, automatic escalation between approvers, and anything that depends on the amount. The quotation amount is recorded and used for the order, but it never changes who approves.

## Configuring the approvers (Settings > Approval rules)

Nothing is assumed. There are **no built-in chains** and no department or Admin fallback. Until an Admin saves a chain for a kind of request, that kind of request cannot be sent: submitting returns `No approval chain is set up for ... Settings > Approval rules`, and the settings page shows a warning with an `Add ... chain` button.

An Admin:

1. Opens Settings > Approval rules. If a kind of request has no chain, the warning offers a button that pre-fills the two stages `Operations approval` and `Accounts approval`.
2. For each stage, opens `Approvers` and ticks the people who may decide it. People without write access to Approvals are shown greyed out with the reason; the server refuses them as well (`... cannot approve requests yet. Give them write access to Approvals in Settings > Users first`).
3. Optionally changes the stage name, the `Late after (working days)` value (default 2), or the order of the stages.
4. Saves. One active chain is allowed per kind of request; amount ranges, departments and backups are not accepted (`422`).

A person's department does not matter. Chetan Gore stays in HR and can still be an Operations approver, provided his account has write access to Approvals. Approvers' email addresses come from their user accounts; none is written into the code or the rules.

Changing the approvers never affects requests already sent: each request keeps a copy of the chain it was submitted with. A submit is also refused when a stage has no active approver left (for example everyone on it was deactivated): `Operations approval has no active approver with Approvals access`.

The page is kept short: the chains, three options (vendor quotation required, tell the requester when late, disposal needs approval) and, folded away, the 10 most recent changes (who saved which chain with which approvers) from the audit trail.

## Who raises, orders and completes a purchase

Only people whose **department is IT Admin**. The check is `user.is_active and user.department == "IT Admin"` (`is_it_admin`, used by `ensure_can_raise` and `can_place_order` in `backend/app/services/approvals.py`). It reads the saved account: never the role name, and nothing the browser sends.

- Only IT Admin department users can **raise** a Procurement request (`403 Only IT Admin users can raise a Procurement request`, also when it is sent for approval), **place the order** (`403 Only IT Admin users can place the order`) and **mark it completed** (`403 Only IT Admin users can complete a Procurement request`). Each also still needs write access to Approvals, as before.
- Ordinary Admin-role users are **not** allowed unless their department is also IT Admin. Operations, Accounts and HR people are not allowed either.
- It does not matter who raised the request: any IT Admin department user can place the order and complete it. Completing still needs an approved request with the order placed.
- The request page follows the API: the order form shows when the API says `can_order`, `Mark completed` when it says `can_complete`, and the New request form does not offer Procurement to anyone else.
- Other kinds of request (disposal, other) keep their own rules.

## Who can see a Procurement request

Seeing is not deciding. A Procurement request can be opened (page, activity list, supporting documents, the list on the Approvals page) by:

- the person who raised it;
- any IT Admin department user (they place the order and complete it);
- an Admin;
- the people named on **the chain the request was sent with**, on any stage: Operations, Accounts, or HR where an HR stage is configured. Their department does not matter and neither does the stage that is open now.

Being in Operations, Accounts or HR is **not** enough; neither is having write access to Approvals. A draft is open to its requester and the IT Admin department only: the chain is attached when the request is sent. Because each request keeps a copy of the chain it was sent with, later changes to the chain neither add nor remove people on requests already sent.

What people may *do* is decided separately, stage by stage: only the people named on the **open** stage can approve, reject or send back, and the first valid answer wins. Everyone else, including the requester and people who can see the request, is refused (`403`, or `409` with the name of the person who decided first). Documents are served through `/api/files/<id>` as well as the request page, and both follow the same rule. Disposal and other requests are unchanged: anyone who can read Approvals can see them.

**Deployment prerequisite:** in the company database the account called `IT Admin` has the Admin role and **no department**. Set its department to IT Admin (Settings > Users > edit) before using the order form with that account, or it will be refused like any other Admin. Departments also give default module access, so check the account's access after changing it.

## Deadlines and resending

A stage is **late** when it has not been decided 2 working days after it opened (the value can be changed per stage). Working days are Monday to Friday; a deadline that would land on a weekend moves to Monday. All dates are worked out in India Standard Time (IST), the company clock. There is no holiday calendar: a request that is not decided in time is simply resent.

- When a stage is late, the **requester** gets one email. Nobody else is activated or alerted, and the approvers can still decide at any time.
- The requester can then press `Resend to approvers`: the stage gets a new 2-working-day deadline and the approvers are emailed again. It is the same request, not a new one, and it can be resent again if it is late again.
- An Admin can press `Add an approver` on a waiting stage at any time (even before the deadline) to bring one more person in, with a reason. They are emailed and are an equal approver from then on. This is audited.
- The setting `Tell the requester when a stage is late` switches the late email off.

## Notifications

All approval emails are queued in the outbox and sent by the background job (every minute). They go through the one company SMTP account (see below). Nothing is sent at the moment of the click.

| When | To | Content |
| --- | --- | --- |
| A stage opens (submit, or the previous stage was approved) | Everyone named on that stage | Request, stage, recommended quotation, deadline, link to the request, and that the first to respond decides |
| Accounts approves | The requester and the IT Admin department | Approved, who decided, and that IT can place the order |
| Rejected or sent back | The requester | Who, and the reason or instructions |
| A stage is late | The requester | How to resend |
| An Admin adds an approver | That person | Request, stage and link |

Each email names the request (`AM-APR-nnnnn`) and carries a link of the form `<APP_BASE_URL>/approvals/<id>`. **`APP_BASE_URL` is set in `backend/.env` (and `.env.example`) to `http://192.168.1.128:5173`.** The same line must be in the `.env` of the server that sends the emails. Without it the email carries only the path `/approvals/<id>`.

Repeated job runs do not resend: each outbox row is sent once. A failed send is retried (3 attempts with growing waits), logged as `EMAIL_RETRY_SCHEDULED`, and after the last attempt marked `FAILED` with an `EMAIL_FAILED` audit record. For vendor emails the person who sent the email (for example the IT Admin who placed the order) is told once and nobody else; approval notices have no sender, so their failure is only logged. Recipients are taken from the saved chain at the moment the stage opens.

The email templates can be edited in Settings > Email. A template an Admin has already customised keeps its text, so check the wording of the approval templates after upgrading.

## History and audit

The request page shows each stage with the people who could decide it, who decided, when, and the comment, for every submission round. Under it, `Activity` lists every recorded event on the request (created, submitted, stage approved, rejected, sent back, resent, an approver added with the reason, quotation and order events), with who did it and when.

Everything is written to the audit trail in the same transaction as the change. The audit table is append-only in the database (triggers refuse updates and deletes). Chain changes record the approvers before and after. 

## Required migrations

| Revision | What it does | Production |
| --- | --- | --- |
| `c3e5a7b9d1f4` | Quotations on approval requests, order columns | Applied 30 Nov 2026 |
| `e6b8c0d2f4a7` | Two columns on `email_outbox`: who sent the email, and a once-only guard for its failure alert | **Not applied yet** (apply before the new code starts) |
| `f7a3c1e9b5d2` | Table `software_usage_entries`: what each usage-based software plan was billed per month (AI spend reads it) | **Not applied yet** (apply after `e6b8c0d2f4a7`, before the new code starts) |
| `d4f6a8c0e2b5` | Table `company_holidays` | Applied 1 Dec 2026. The table is empty and **no longer used** (the holiday calendar was removed from the approval rules). |

`d4f6a8c0e2b5` is additive (one new table, no change to existing rows). The application no longer reads it, so it is harmless where it exists and not needed where it does not. A later migration can drop it.

## Production setup, in order

1. Back up the database, then from `backend` run `alembic upgrade head`. Check `alembic current` prints `a9d4b7e1c3f5 (head)` (the last revision, `a9d4b7e1c3f5`, belongs to the invoice import and follows `f7a3c1e9b5d2`). (The company database was brought to `d4f6a8c0e2b5` on 1 Dec 2026; `e6b8c0d2f4a7` and `f7a3c1e9b5d2` are still to apply.)
2. Deploy the new code and restart the service. Startup refuses to run if the revision is behind.
3. In `backend/.env` set `APP_BASE_URL` (and confirm the SMTP settings, which already work).
4. Settings > Users: the IT Admin account needs the IT Admin department (done on the company database on 1 Dec 2026); confirm Rahul Roshan, Nikhil Raut, Chetan Gore, Manohar Naik and Vrinda Sawant each have write access to Approvals (they do today).
5. Settings > Approval rules: add the `Procurement` chain with `Operations approval` = Rahul, Nikhil, Chetan and `Accounts approval` = Manohar, Vrinda. Replacement needs no chain. Disposal and other requests only need a chain if the company uses approval for them (disposal approval is off by default).
6. Check with one real request before relying on it.

## Tests

- Backend: `tests/integration/test_approval_policy.py` (policy, concurrency, permissions, notifications, retries, deadlines, time zones, configuration), `test_approvals.py`, `test_quotation_flow.py`.
- Frontend: approval request page, approval rules panel and quotation components.
- The browser workflows were run against a temporary local copy of the app on a scratch database with a local test mail server. The company database was not used.
