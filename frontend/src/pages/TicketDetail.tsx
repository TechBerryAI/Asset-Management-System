import { useEffect, useState, type FormEvent } from 'react';
import { Link, useParams } from 'react-router-dom';
import { api } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import ModuleLink from '../components/ModuleLink';
import PageHeader from '../components/PageHeader';
import SearchableSelect from '../components/SearchableSelect';
import StatusBadge from '../components/StatusBadge';
import { assetSelectLabel, formatDisplayDate, formatIstDateTime } from '../format';
import { useNotice } from '../notice/NoticeContext';
import type { AssetListItem, AssetTicketRow, Repair } from '../types';

// Moves allowed from each status (the server checks the same list).
const NEXT: Record<string, string[]> = {
  NEW: ['UNDER_DIAGNOSIS', 'SENT_TO_VENDOR', 'IN_REPAIR', 'WAITING_APPROVAL', 'RESOLVED', 'CLOSED'],
  UNDER_DIAGNOSIS: ['SENT_TO_VENDOR', 'IN_REPAIR', 'WAITING_APPROVAL', 'RESOLVED', 'CLOSED'],
  SENT_TO_VENDOR: ['UNDER_DIAGNOSIS', 'IN_REPAIR', 'WAITING_APPROVAL', 'RESOLVED', 'CLOSED'],
  IN_REPAIR: ['UNDER_DIAGNOSIS', 'SENT_TO_VENDOR', 'WAITING_APPROVAL', 'RESOLVED', 'CLOSED'],
  WAITING_APPROVAL: ['UNDER_DIAGNOSIS', 'SENT_TO_VENDOR', 'IN_REPAIR', 'RESOLVED', 'CLOSED'],
  RESOLVED: ['CLOSED', 'UNDER_DIAGNOSIS'],
  CLOSED: ['UNDER_DIAGNOSIS'],
};
const LABELS: Record<string, string> = {
  NEW: 'New',
  UNDER_DIAGNOSIS: 'Under diagnosis',
  SENT_TO_VENDOR: 'Sent to vendor',
  IN_REPAIR: 'In repair',
  WAITING_APPROVAL: 'Waiting for approval',
  RESOLVED: 'Resolved',
  CLOSED: 'Closed',
};

export default function TicketDetail() {
  const { id } = useParams();
  const { canRead, canWrite } = useAuth();
  const { notify } = useNotice();
  const canEdit = canWrite('tickets');
  const [ticket, setTicket] = useState<AssetTicketRow | null>(null);
  const [error, setError] = useState('');
  const [nextStatus, setNextStatus] = useState('');
  const [assets, setAssets] = useState<AssetListItem[]>([]);
  const [matchId, setMatchId] = useState('');
  const [repairs, setRepairs] = useState<Repair[]>([]);
  const [busy, setBusy] = useState(false);

  async function load() {
    const row = await api<AssetTicketRow>(`/api/tickets/${id}`);
    setTicket(row);
    setError('');
    if (row.asset_id && canRead('repairs')) {
      api<Repair[]>('/api/repairs')
        .then((all) => setRepairs(all.filter((r) => r.asset_id === row.asset_id && r.status === 'In Progress')))
        .catch(() => setRepairs([]));
    }
  }

  useEffect(() => {
    void load().catch((err) => setError(err instanceof Error ? err.message : 'Could not load the ticket'));
    // Reload when the ticket changes.
    // oxlint-disable-next-line react-hooks/exhaustive-deps
  }, [id]);

  useEffect(() => {
    if (ticket?.needs_asset_match && canRead('assets') && !assets.length) {
      void api<AssetListItem[]>('/api/assets').then(setAssets).catch(() => undefined);
    }
  }, [ticket?.needs_asset_match, canRead, assets.length]);

  async function post(path: string, body: unknown, done: string) {
    setBusy(true);
    setError('');
    try {
      setTicket(await api<AssetTicketRow>(`/api/tickets/${id}/${path}`, { method: 'POST', body: JSON.stringify(body) }));
      notify(done);
      return true;
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed');
      return false;
    } finally {
      setBusy(false);
    }
  }

  async function changeStatus(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    const fd = new FormData(form);
    const comment = String(fd.get('comment') || '').trim() || null;
    const ok = await post(
      'status',
      { status: nextStatus, comment, resolution: nextStatus === 'RESOLVED' ? comment : null },
      `Status changed to ${LABELS[nextStatus]}.`,
    );
    if (ok) {
      form.reset();
      setNextStatus('');
    }
  }

  async function addComment(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    const body = String(new FormData(form).get('body') || '').trim();
    if (body && (await post('comments', { body }, 'Comment added.'))) form.reset();
  }

  if (error && !ticket) return <div className="alert error">{error}</div>;
  if (!ticket) return <p className="muted">Loading…</p>;

  return (
    <div>
      <PageHeader
        title={`${ticket.ticket_no} · ${ticket.title}`}
        subtitle={ticket.external_system === 'TASQBERRY' ? `From TasQBerry ticket ${ticket.external_ticket_id}` : 'Raised here'}
        actions={
          <>
            <Link className="btn" to="/tickets">
              Back
            </Link>
          </>
        }
      />
      {error ? <div className="alert error">{error}</div> : null}

      <div className="two-col">
        <section className="panel">
          <h2>Issue</h2>
          <dl className="detail-list">
            <div>
              <dt>Status</dt>
              <dd>
                <StatusBadge status={ticket.status} label={ticket.status_label} />
                {ticket.external_status ? <span className="muted"> · TasQBerry: {ticket.external_status}</span> : null}
              </dd>
            </div>
            <div>
              <dt>Priority</dt>
              <dd>
                {ticket.priority.charAt(0) + ticket.priority.slice(1).toLowerCase()}
                {ticket.external_priority ? ` (TasQBerry ${ticket.external_priority})` : ''}
              </dd>
            </div>
            <div>
              <dt>Description</dt>
              <dd>{ticket.description || '—'}</dd>
            </div>
            <div>
              <dt>Reported by</dt>
              <dd>
                {ticket.employee_name || ticket.reporter_name || '—'}
                {ticket.reporter_code ? ` (${ticket.reporter_code})` : ''}
              </dd>
            </div>
            {ticket.external_url ? (
              <div>
                <dt>TasQBerry</dt>
                <dd>
                  <a href={ticket.external_url} target="_blank" rel="noreferrer">
                    Open ticket {ticket.external_ticket_id}
                  </a>
                </dd>
              </div>
            ) : null}
            {ticket.resolution ? (
              <div>
                <dt>Resolution</dt>
                <dd>{ticket.resolution}</dd>
              </div>
            ) : null}
          </dl>
        </section>

        <section className="panel">
          <h2>Asset</h2>
          {ticket.asset_id ? (
            <dl className="detail-list">
              <div>
                <dt>Asset</dt>
                <dd>
                  <ModuleLink module="assets" to={`/assets/${ticket.asset_id}`}>
                    {ticket.asset_code}
                  </ModuleLink>{' '}
                  {ticket.asset_name}
                </dd>
              </div>
              <div>
                <dt>Serial number</dt>
                <dd>{ticket.serial_number || '—'}</dd>
              </div>
              <div>
                <dt>Asset status</dt>
                <dd>{ticket.asset_status ? <StatusBadge status={ticket.asset_status} /> : '—'}</dd>
              </div>
              <div>
                <dt>Warranty until</dt>
                <dd>{formatDisplayDate(ticket.warranty_expiry_date)}</dd>
              </div>
              <div>
                <dt>Department</dt>
                <dd>{ticket.holder_department || '—'}</dd>
              </div>
              <div>
                <dt>Matched by</dt>
                <dd>{ticket.match_method?.replaceAll('_', ' ') || '—'}</dd>
              </div>
            </dl>
          ) : (
            <>
              <div className="alert warning">
                No asset matched. Sent: asset code {ticket.asset_code_hint || '—'}, serial {ticket.serial_hint || '—'}.
              </div>
              {canEdit && canRead('assets') ? (
                <div className="inline-form">
                  <SearchableSelect
                    name="match_asset"
                    value={matchId}
                    placeholder="Choose the asset…"
                    options={assets.map((a) => ({ value: String(a.id), label: assetSelectLabel(a) }))}
                    onChange={setMatchId}
                  />
                  <button
                    type="button"
                    className="btn primary"
                    disabled={!matchId || busy}
                    onClick={() => void post('match', { asset_id: Number(matchId) }, 'Ticket matched to the asset.')}
                  >
                    Match asset
                  </button>
                </div>
              ) : null}
            </>
          )}
          {canEdit && ticket.asset_id && !ticket.repair_id && repairs.length ? (
            <div className="inline-form">
              <span className="muted">Open repair for this asset:</span>
              {repairs.map((r) => (
                <button key={r.id} type="button" className="btn compact" disabled={busy} onClick={() => void post('link-repair', { repair_id: r.id }, 'Repair linked.')}>
                  Link repair of {formatDisplayDate(r.repair_date)}
                </button>
              ))}
            </div>
          ) : null}
          {ticket.repair_id ? <p className="muted">Linked repair: AM-REP-{String(ticket.repair_id).padStart(5, '0')}</p> : null}
        </section>
      </div>

      {canEdit ? (
        <form className="panel form-grid" onSubmit={changeStatus}>
          <h2 className="full">Change status</h2>
          <label>
            New status
            <select value={nextStatus} onChange={(e) => setNextStatus(e.target.value)} required>
              <option value="">Select…</option>
              {(NEXT[ticket.status] ?? []).map((s) => (
                <option key={s} value={s}>
                  {LABELS[s]}
                </option>
              ))}
            </select>
          </label>
          <label className="full">
            {nextStatus === 'RESOLVED' ? 'Resolution (required)' : 'Comment (sent to TasQBerry with the status)'}
            <textarea name="comment" rows={2} required={nextStatus === 'RESOLVED'} />
          </label>
          <div className="form-actions full">
            <button className="btn primary" disabled={busy || !nextStatus}>
              Save status
            </button>
          </div>
        </form>
      ) : null}

      <section className="panel">
        <h2>Activity</h2>
        {ticket.comments.length === 0 ? (
          <p className="muted">No comments yet.</p>
        ) : (
          <ol className="timeline">
            {ticket.comments.map((c) => (
              <li key={c.id}>
                <div className="timeline-body">
                  <div className="timeline-meta">
                    <strong>{c.author_name || 'Unknown'}</strong>
                    <span className="timeline-date">
                      {c.source === 'tasqberry' ? 'TasQBerry · ' : ''}
                      {formatIstDateTime(c.created_at)}
                    </span>
                  </div>
                  <p>{c.body}</p>
                </div>
              </li>
            ))}
          </ol>
        )}
        {canEdit ? (
          <form className="inline-form" onSubmit={addComment}>
            <textarea name="body" rows={2} placeholder="Add an internal note" aria-label="Comment" />
            <button className="btn" disabled={busy}>
              Add comment
            </button>
          </form>
        ) : null}
      </section>
    </div>
  );
}
