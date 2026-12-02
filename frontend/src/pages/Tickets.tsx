import { useEffect, useMemo, useState, type FormEvent } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { api } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import PageHeader from '../components/PageHeader';
import SearchableSelect from '../components/SearchableSelect';
import SearchBar from '../components/SearchBar';
import StatusBadge from '../components/StatusBadge';
import { assetSelectLabel, formatDisplayDateTime } from '../format';
import { useNotice } from '../notice/NoticeContext';
import { useSilentRefresh } from '../refresh/useSilentRefresh';
import { matchesSearch } from '../search';
import type { AssetListItem, AssetTicketRow } from '../types';

type Tab = 'open' | 'match' | 'all';

const PRIORITIES = ['LOW', 'NORMAL', 'HIGH', 'CRITICAL'];

export default function Tickets() {
  const { canRead, canWrite, isAdmin } = useAuth();
  const { notify } = useNotice();
  const navigate = useNavigate();
  const canEdit = canWrite('tickets');
  const [tab, setTab] = useState<Tab>('open');
  const [rows, setRows] = useState<AssetTicketRow[] | null>(null);
  const [q, setQ] = useState('');
  const [error, setError] = useState('');
  const [showForm, setShowForm] = useState(false);
  const [assets, setAssets] = useState<AssetListItem[]>([]);
  const [assetId, setAssetId] = useState('');

  async function load(which: Tab = tab) {
    const query = which === 'open' ? '?open_only=true' : which === 'match' ? '?needs_match=true' : '';
    setRows(await api<AssetTicketRow[]>(`/api/tickets${query}`));
    setError('');
  }

  useEffect(() => {
    setRows(null);
    void load(tab).catch((err) => setError(err instanceof Error ? err.message : 'Could not load tickets'));
    // Reload when the tab changes.
    // oxlint-disable-next-line react-hooks/exhaustive-deps
  }, [tab]);

  useSilentRefresh(() => load().catch(() => undefined));

  useEffect(() => {
    if (showForm && canRead('assets') && !assets.length) {
      void api<AssetListItem[]>('/api/assets').then(setAssets).catch(() => undefined);
    }
  }, [showForm, canRead, assets.length]);

  const visible = useMemo(
    () =>
      (rows ?? []).filter((t) =>
        matchesSearch(q, [t.ticket_no, t.title, t.asset_code, t.reporter_name, t.external_ticket_id, t.status_label]),
      ),
    [rows, q],
  );

  async function create(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const fd = new FormData(e.currentTarget);
    try {
      const row = await api<AssetTicketRow>('/api/tickets', {
        method: 'POST',
        body: JSON.stringify({
          title: String(fd.get('title') || '').trim(),
          description: String(fd.get('description') || '').trim() || null,
          asset_id: assetId ? Number(assetId) : null,
          priority: fd.get('priority'),
        }),
      });
      setShowForm(false);
      setAssetId('');
      notify(`${row.ticket_no} opened.`);
      navigate(`/tickets/${row.id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not open the ticket');
    }
  }

  return (
    <div>
      <PageHeader
        title="Asset tickets"
        subtitle="Asset issues reported by employees in TasQBerry or raised here, matched to the asset they are about."
        actions={
          <>
            {isAdmin ? (
              // Connection details are configuration, so they live in Settings.
              <Link className="btn" to="/settings?tab=integrations">
                Integration settings
              </Link>
            ) : null}
            {canEdit ? (
              <button type="button" className="btn primary" onClick={() => setShowForm(true)}>
                New ticket
              </button>
            ) : null}
          </>
        }
      />
      {error ? <div className="alert error">{error}</div> : null}
      <div className="settings-tabs" role="tablist" aria-label="Ticket lists">
        {(
          [
            ['open', 'Open'],
            ['match', 'Needs asset match'],
            ['all', 'All'],
          ] as const
        ).map(([key, label]) => (
          <button key={key} type="button" role="tab" aria-selected={tab === key} className={tab === key ? 'active' : ''} onClick={() => setTab(key)}>
            {label}
          </button>
        ))}
      </div>
      <SearchBar value={q} onChange={setQ} placeholder="Search ticket, title, asset, reporter, TasQBerry id" />
      <section className="panel">
        <div className="table-scroll">
          <table className="audit-table">
            <thead>
              <tr>
                <th>Ticket</th>
                <th>Source</th>
                <th>Title</th>
                <th>Asset</th>
                <th>Reported by</th>
                <th>Priority</th>
                <th>Status</th>
                <th>Opened</th>
              </tr>
            </thead>
            <tbody>
              {rows === null ? (
                <tr>
                  <td colSpan={8} className="muted">
                    Loading…
                  </td>
                </tr>
              ) : visible.length === 0 ? (
                <tr>
                  <td colSpan={8} className="muted">
                    {tab === 'match' ? 'Every ticket is matched to an asset.' : 'No tickets.'}
                  </td>
                </tr>
              ) : (
                visible.map((t) => (
                  <tr key={t.id} className="audit-row" onClick={() => navigate(`/tickets/${t.id}`)}>
                    <td className="nowrap">
                      <Link to={`/tickets/${t.id}`} onClick={(e) => e.stopPropagation()}>
                        {t.ticket_no}
                      </Link>
                    </td>
                    <td>{t.external_system === 'TASQBERRY' ? `TasQBerry ${t.external_ticket_id}` : 'Raised here'}</td>
                    <td>{t.title}</td>
                    <td>{t.asset_code ?? <span className="badge badge-amber">Needs match</span>}</td>
                    <td>{t.employee_name || t.reporter_name || '—'}</td>
                    <td>
                      <StatusBadge status={t.priority} label={t.priority.charAt(0) + t.priority.slice(1).toLowerCase()} />
                    </td>
                    <td>
                      <StatusBadge status={t.status} label={t.status_label} />
                    </td>
                    <td className="nowrap">{formatDisplayDateTime(t.created_at)}</td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </section>

      {showForm ? (
        <div className="modal-backdrop" onClick={() => setShowForm(false)}>
          <div className="modal" role="dialog" aria-modal="true" aria-labelledby="ticket-form-title" onClick={(e) => e.stopPropagation()}>
            <form onSubmit={create}>
              <h3 id="ticket-form-title">New asset ticket</h3>
              <label>
                Title
                <input name="title" required minLength={3} maxLength={300} />
              </label>
              <label>
                Description
                <textarea name="description" rows={3} />
              </label>
              {canRead('assets') ? (
                <label>
                  Asset
                  <SearchableSelect
                    name="asset_id"
                    value={assetId}
                    placeholder="Select asset…"
                    options={assets.map((a) => ({ value: String(a.id), label: assetSelectLabel(a) }))}
                    onChange={setAssetId}
                  />
                </label>
              ) : null}
              <label>
                Priority
                <select name="priority" defaultValue="NORMAL">
                  {PRIORITIES.map((p) => (
                    <option key={p} value={p}>
                      {p.charAt(0) + p.slice(1).toLowerCase()}
                    </option>
                  ))}
                </select>
              </label>
              <div className="form-actions">
                <button type="button" className="btn" onClick={() => setShowForm(false)}>
                  Cancel
                </button>
                <button className="btn primary">Open ticket</button>
              </div>
            </form>
          </div>
        </div>
      ) : null}
    </div>
  );
}
