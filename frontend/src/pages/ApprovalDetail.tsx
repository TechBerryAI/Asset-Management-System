import { useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { api, downloadFile } from '../api/client';
import { approvalAmount, TYPE_LABELS } from '../approvalFormat';
import { useAuth } from '../auth/AuthContext';
import ApprovalQuotations from '../components/ApprovalQuotations';
import ApprovalRequestForm from '../components/ApprovalRequestForm';
import ModuleLink from '../components/ModuleLink';
import PageHeader from '../components/PageHeader';
import StatusBadge from '../components/StatusBadge';
import { formatFileSize, formatIstDateTime } from '../format';
import { useNotice } from '../notice/NoticeContext';
import type { ApprovalEvent, ApprovalRequestRow, ApproverOption } from '../types';

type Action = 'approve' | 'reject' | 'send-back' | 'cancel' | 'complete';

const ACTION_TEXT: Record<Action, { title: string; button: string; needsComment: boolean; done: string; label: string }> = {
  approve: { title: 'Approve request', button: 'Approve', needsComment: false, done: 'approved', label: 'Comment (optional)' },
  reject: { title: 'Reject request', button: 'Reject', needsComment: true, done: 'rejected', label: 'Reason for rejecting (required)' },
  'send-back': {
    title: 'Send back for changes',
    button: 'Send back',
    needsComment: true,
    done: 'sent back',
    label: 'Correction instructions for the requester (required)',
  },
  cancel: { title: 'Cancel request', button: 'Cancel request', needsComment: true, done: 'cancelled', label: 'Reason for cancelling (required)' },
  complete: { title: 'Mark completed', button: 'Mark completed', needsComment: false, done: 'marked completed', label: 'Comment (optional)' },
};

export default function ApprovalDetail() {
  const { id } = useParams();
  const { user, isAdmin, canWrite } = useAuth();
  const { notify } = useNotice();
  const [req, setReq] = useState<ApprovalRequestRow | null>(null);
  const [error, setError] = useState('');
  const [action, setAction] = useState<Action | null>(null);
  const [comment, setComment] = useState('');
  const [busy, setBusy] = useState(false);
  const [editing, setEditing] = useState(false);
  const [reassigning, setReassigning] = useState(false);
  const [people, setPeople] = useState<ApproverOption[]>([]);
  const [assignee, setAssignee] = useState('');
  const [assignNote, setAssignNote] = useState('');
  const [events, setEvents] = useState<ApprovalEvent[]>([]);

  async function load() {
    setReq(await api<ApprovalRequestRow>(`/api/approvals/${id}`));
    setError('');
    setEvents(await api<ApprovalEvent[]>(`/api/approvals/${id}/events`).catch(() => []));
  }

  useEffect(() => {
    void load().catch((err) => setError(err instanceof Error ? err.message : 'Could not load the request'));
    // Reload when the request changes.
    // oxlint-disable-next-line react-hooks/exhaustive-deps
  }, [id]);

  if (error && !req) return <div className="alert error">{error}</div>;
  if (!req) return <p className="muted">Loading…</p>;

  const mine = req.requested_by_user_id === user?.id;
  const open = ['DRAFT', 'PENDING', 'SENT_BACK'].includes(req.status);
  const buys = req.request_type === 'PROCUREMENT';
  const recommended = req.quotations.find((q) => q.selected) ?? null;
  const canCancel = (open && (mine || isAdmin)) || (req.status === 'APPROVED' && isAdmin);
  const rounds = Array.from(new Set(req.steps.map((s) => s.round))).sort((a, b) => b - a);

  async function run() {
    if (!action || !req) return;
    const spec = ACTION_TEXT[action];
    if (spec.needsComment && !comment.trim()) return setError('Add a comment.');
    setBusy(true);
    setError('');
    try {
      const row = await api<ApprovalRequestRow>(`/api/approvals/${req.id}/${action}`, {
        method: 'POST',
        body: JSON.stringify({ comment: comment.trim() || null }),
      });
      setReq(row);
      setAction(null);
      setComment('');
      notify(`${row.reference_no} ${spec.done}.`);
      setEvents(await api<ApprovalEvent[]>(`/api/approvals/${row.id}/events`).catch(() => []));
    } catch (err) {
      // Someone may have decided first. Show who, and refresh so the buttons match the request.
      setError(err instanceof Error ? err.message : 'Failed');
      try {
        const fresh = await api<ApprovalRequestRow>(`/api/approvals/${req.id}`);
        setReq(fresh);
        if (!fresh.can_act) setAction(null);
        setEvents(await api<ApprovalEvent[]>(`/api/approvals/${req.id}/events`).catch(() => []));
      } catch {
        /* keep what is on screen */
      }
    } finally {
      setBusy(false);
    }
  }

  async function submit() {
    if (!req) return;
    setBusy(true);
    setError('');
    try {
      const row = await api<ApprovalRequestRow>(`/api/approvals/${req.id}/submit`, { method: 'POST' });
      setReq(row);
      notify(`${row.reference_no} submitted for approval.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not submit');
    } finally {
      setBusy(false);
    }
  }

  async function resend() {
    if (!req) return;
    setBusy(true);
    setError('');
    try {
      const row = await api<ApprovalRequestRow>(`/api/approvals/${req.id}/resend`, { method: 'POST' });
      setReq(row);
      notify(`${row.reference_no} resent to the approvers.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not resend');
    } finally {
      setBusy(false);
    }
  }

  async function openReassign() {
    setReassigning(true);
    setError('');
    if (people.length === 0) {
      try {
        setPeople(await api<ApproverOption[]>('/api/approvals/approvers'));
      } catch (err) {
        setError(err instanceof Error ? err.message : 'Could not load the people list');
      }
    }
  }

  async function reassign() {
    if (!req || !assignee) return;
    setBusy(true);
    setError('');
    try {
      const row = await api<ApprovalRequestRow>(`/api/approvals/${req.id}/reassign`, {
        method: 'POST',
        body: JSON.stringify({ user_id: Number(assignee), comment: assignNote.trim() || null }),
      });
      setReq(row);
      setReassigning(false);
      setAssignee('');
      setAssignNote('');
      notify('Approver added to this step.');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not reassign');
    } finally {
      setBusy(false);
    }
  }

  const STEP_WORDS: Record<string, string> = { APPROVED: 'Approved', REJECTED: 'Rejected', SENT_BACK: 'Sent back' };

  return (
    <div>
      <PageHeader
        title={`${req.reference_no} · ${req.title}`}
        subtitle={`${TYPE_LABELS[req.request_type]} · raised by ${req.requested_by_name}${req.department ? ` (${req.department})` : ''}`}
        actions={
          <>
            <Link className="btn" to="/approvals">
              Back
            </Link>
            {req.can_act ? (
              <>
                <button type="button" className="btn" onClick={() => setAction('send-back')}>
                  Send back
                </button>
                <button type="button" className="btn danger" onClick={() => setAction('reject')}>
                  Reject
                </button>
                <button type="button" className="btn primary" onClick={() => setAction('approve')}>
                  Approve
                </button>
              </>
            ) : null}
            {req.can_resend ? (
              <button type="button" className="btn primary" disabled={busy} onClick={() => void resend()}>
                Resend to approvers
              </button>
            ) : null}
            {req.can_reassign ? (
              <button type="button" className="btn" onClick={() => void openReassign()}>
                Add an approver
              </button>
            ) : null}
            {req.can_edit ? (
              <>
                <button type="button" className="btn" onClick={() => setEditing(true)}>
                  Edit
                </button>
                <button type="button" className="btn primary" disabled={busy} onClick={() => void submit()}>
                  {req.status === 'SENT_BACK' ? 'Resubmit' : buys ? 'Send for approval' : 'Submit for approval'}
                </button>
              </>
            ) : null}
            {req.status === 'APPROVED' && (canWrite('approvals') || isAdmin) && (!buys || req.order_placed_at) ? (
              <button type="button" className="btn" onClick={() => setAction('complete')}>
                Mark completed
              </button>
            ) : null}
            {canCancel ? (
              <button type="button" className="btn" onClick={() => setAction('cancel')}>
                Cancel request
              </button>
            ) : null}
          </>
        }
      />
      {error ? <div className="alert error">{error}</div> : null}
      {req.can_resend ? (
        <div className="alert warning">
          {req.current_step_label ?? 'The current step'} has not decided this request within its deadline. Resend it to ask
          the approvers again with a new deadline.
        </div>
      ) : null}
      {req.status === 'APPROVED' && req.request_type === 'DISPOSAL' && req.asset_id ? (
        <div className="alert success">
          Disposal approved. The asset can now be dumped from its{' '}
          <ModuleLink module="assets" to={`/assets/${req.asset_id}`}>
            asset page
          </ModuleLink>
          ; dumping it completes this request.
        </div>
      ) : null}

      <div className="two-col">
        <section className="panel">
          <h2>Request</h2>
          <dl className="detail-list">
            <div>
              <dt>Status</dt>
              <dd>
                <StatusBadge status={req.status} />
                {req.stage_label && req.stage_label.toLowerCase() !== req.status.toLowerCase().replace('_', ' ') ? (
                  <span className="muted"> · {req.stage_label}</span>
                ) : null}
                {req.current_step_label ? <span className="muted"> · waiting for {req.current_step_label}</span> : null}
              </dd>
            </div>
            <div>
              <dt>Reason</dt>
              <dd>{req.details || '—'}</dd>
            </div>
            {req.asset_code ? (
              <div>
                <dt>Asset</dt>
                <dd>
                  <ModuleLink module="assets" to={`/assets/${req.asset_id}`}>
                    {req.asset_code}
                  </ModuleLink>
                </dd>
              </div>
            ) : null}
            {req.item_description ? (
              <div>
                <dt>Item</dt>
                <dd>
                  {req.item_description}
                  {req.quantity ? ` × ${req.quantity}` : ''}
                </dd>
              </div>
            ) : null}
            {req.specifications ? (
              <div>
                <dt>Specifications</dt>
                <dd>{req.specifications}</dd>
              </div>
            ) : null}
            <div>
              <dt>{recommended ? 'Recommended quotation' : 'Estimated amount'}</dt>
              <dd>
                {recommended
                  ? `${approvalAmount(recommended.amount, recommended.currency)} · ${recommended.vendor_name}`
                  : approvalAmount(req.estimated_cost, req.currency)}
              </dd>
            </div>
            <div>
              <dt>Approval chain</dt>
              <dd>{req.rule_name || 'Chosen when submitted'}</dd>
            </div>
            <div>
              <dt>Submitted</dt>
              <dd>{req.submitted_at ? formatIstDateTime(req.submitted_at) : 'Not yet'}</dd>
            </div>
            {req.completion_note ? (
              <div>
                <dt>Completion</dt>
                <dd>{req.completion_note}</dd>
              </div>
            ) : null}
          </dl>
        </section>

        <section className="panel">
          <h2>Supporting documents</h2>
          {req.documents.length === 0 ? (
            <p className="muted">No documents attached.</p>
          ) : (
            <ul className="doc-list">
              {req.documents.map((d) => (
                <li key={d.id}>
                  <button
                    type="button"
                    className="link-btn"
                    onClick={() => void downloadFile(`/api/approvals/${req.id}/documents/${d.id}`, d.file_name)}
                  >
                    {d.file_name}
                  </button>
                  <small className="muted">
                    {' '}
                    {formatFileSize(d.size_bytes)} · {d.uploaded_by} · {formatIstDateTime(d.uploaded_at)}
                  </small>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>

      {buys ? (
        <ApprovalQuotations
          req={req}
          onChange={(row) => {
            setReq(row);
            setError('');
            void api<ApprovalEvent[]>(`/api/approvals/${row.id}/events`)
              .then(setEvents)
              .catch(() => undefined);
          }}
        />
      ) : null}

      <section className="panel">
        <h2>Approval history</h2>
        {rounds.length === 0 ? (
          <p className="muted">Not submitted yet. The approval chain is chosen when the request is submitted.</p>
        ) : (
          rounds.map((round) => (
            <div key={round} className="approval-round">
              {rounds.length > 1 ? <p className="confirm-kicker">Submission {round}</p> : null}
              <ol className="timeline">
                {req.steps
                  .filter((s) => s.round === round)
                  .map((s) => (
                    <li key={s.id} className={`approval-step step-${s.status.toLowerCase()}`}>
                      <div className="timeline-body">
                        <div className="timeline-meta">
                          <strong>
                            Step {s.step_no}: {s.label}
                          </strong>
                          <StatusBadge status={s.status} />
                        </div>
                        <p className="muted">
                          Can decide: {s.approver_names.join(', ') || 'nobody is set up'} · late after {s.time_limit_days}{' '}
                          working day(s)
                          {s.status === 'PENDING' ? ' · the first to decide closes this step' : ''}
                        </p>
                        {s.status === 'PENDING' && s.due_at ? (
                          <p className="muted">
                            Due {formatIstDateTime(s.due_at)}
                            {s.reminded_at ? ' · the requester was told it is late' : ''}
                          </p>
                        ) : null}
                        {s.acted_at ? (
                          <p>
                            {STEP_WORDS[s.status] ?? s.status} by {s.acted_by_name} · {formatIstDateTime(s.acted_at)}
                            {s.comment ? <span className="approval-comment">“{s.comment}”</span> : null}
                          </p>
                        ) : null}
                      </div>
                    </li>
                  ))}
              </ol>
            </div>
          ))
        )}
      </section>

      {reassigning ? (
        <div className="modal-backdrop" onClick={() => !busy && setReassigning(false)}>
          <div className="modal confirm-modal" role="dialog" aria-modal="true" aria-labelledby="approval-reassign-title" onClick={(e) => e.stopPropagation()}>
            <p className="confirm-kicker">{req.reference_no}</p>
            <h3 id="approval-reassign-title">Add an approver to this step</h3>
            <p className="muted">
              The person is told by email and can decide {req.current_step_label ?? 'this step'}. The first to decide closes the
              step. This is recorded in the audit trail.
            </p>
            {error ? <div className="alert error">{error}</div> : null}
            <label>
              Person
              <select value={assignee} onChange={(e) => setAssignee(e.target.value)}>
                <option value="">Choose a person</option>
                {people.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                    {p.department ? ` (${p.department})` : ''}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Reason (optional)
              <input value={assignNote} onChange={(e) => setAssignNote(e.target.value)} maxLength={1000} />
            </label>
            <div className="form-actions">
              <button type="button" className="btn" disabled={busy} onClick={() => setReassigning(false)}>
                Close
              </button>
              <button type="button" className="btn primary" disabled={busy || !assignee} onClick={() => void reassign()}>
                Add approver
              </button>
            </div>
          </div>
        </div>
      ) : null}

      <section className="panel" aria-label="Activity">
        <h2>Activity</h2>
        {events.length === 0 ? (
          <p className="muted">Nothing recorded yet.</p>
        ) : (
          <ul className="doc-list">
            {events.map((e) => (
              <li key={e.id}>
                <small className="muted">{formatIstDateTime(e.created_at)}</small> · <strong>{e.actor_name ?? 'System'}</strong> ·{' '}
                {e.summary ?? e.action}
                {e.reason ? <span className="approval-comment">“{e.reason}”</span> : null}
              </li>
            ))}
          </ul>
        )}
      </section>

      {action ? (
        <div className="modal-backdrop" onClick={() => !busy && setAction(null)}>
          <div className="modal confirm-modal" role="dialog" aria-modal="true" aria-labelledby="approval-action-title" onClick={(e) => e.stopPropagation()}>
            <p className="confirm-kicker">{req.reference_no}</p>
            <h3 id="approval-action-title">{ACTION_TEXT[action].title}</h3>
            {error ? <div className="alert error">{error}</div> : null}
            <label>
              {ACTION_TEXT[action].label}
              <textarea rows={3} value={comment} onChange={(e) => setComment(e.target.value)} autoFocus />
            </label>
            <div className="form-actions">
              <button type="button" className="btn" disabled={busy} onClick={() => setAction(null)}>
                Close
              </button>
              <button
                type="button"
                className={`btn ${action === 'reject' || action === 'cancel' ? 'danger' : 'primary'}`}
                disabled={busy || (ACTION_TEXT[action].needsComment && !comment.trim())}
                onClick={() => void run()}
              >
                {busy ? 'Saving…' : ACTION_TEXT[action].button}
              </button>
            </div>
          </div>
        </div>
      ) : null}

      {editing ? (
        <ApprovalRequestForm
          initial={req}
          onClose={() => setEditing(false)}
          onSaved={(row) => {
            setEditing(false);
            setReq(row);
            notify(`${row.reference_no} saved.`);
          }}
        />
      ) : null}
    </div>
  );
}
