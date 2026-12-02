import { useEffect, useMemo, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { api } from '../api/client';
import { approvalAmount, SHORT_TYPE } from '../approvalFormat';
import { useAuth } from '../auth/AuthContext';
import ApprovalRequestForm from '../components/ApprovalRequestForm';
import PageHeader from '../components/PageHeader';
import SearchBar from '../components/SearchBar';
import StatusBadge from '../components/StatusBadge';
import { formatDisplayDateTime } from '../format';
import { useNotice } from '../notice/NoticeContext';
import { useSilentRefresh } from '../refresh/useSilentRefresh';
import { matchesSearch } from '../search';
import type { ApprovalRequestRow, ApprovalType } from '../types';

type Tab = 'waiting' | 'mine' | 'all';

export default function Approvals() {
  const { canRead, canWrite } = useAuth();
  const { notify } = useNotice();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const [tab, setTab] = useState<Tab>('waiting');
  const [rows, setRows] = useState<ApprovalRequestRow[] | null>(null);
  const [counts, setCounts] = useState<{ waiting: number; mine: number }>({ waiting: 0, mine: 0 });
  const [q, setQ] = useState('');
  const [status, setStatus] = useState('');
  const [error, setError] = useState('');
  const newType = params.get('new') as ApprovalType | null;
  const newAsset = params.get('asset');
  const [showForm, setShowForm] = useState(Boolean(newType));

  async function load(which: Tab = tab) {
    const path = which === 'waiting' ? '/api/approvals/waiting' : which === 'mine' ? '/api/approvals/mine' : '/api/approvals';
    const [list, waiting, mine] = await Promise.all([
      api<ApprovalRequestRow[]>(path),
      api<{ count: number }>('/api/approvals/waiting/count'),
      api<ApprovalRequestRow[]>('/api/approvals/mine'),
    ]);
    setRows(list);
    setCounts({ waiting: waiting.count, mine: mine.length });
    setError('');
  }

  useEffect(() => {
    setRows(null);
    void load(tab).catch((err) => setError(err instanceof Error ? err.message : 'Could not load requests'));
    // Reload when the tab changes.
    // oxlint-disable-next-line react-hooks/exhaustive-deps
  }, [tab]);

  useSilentRefresh(() => load().catch(() => undefined));

  const visible = useMemo(
    () =>
      (rows ?? []).filter(
        (r) =>
          (!status || r.status === status) &&
          matchesSearch(q, [r.reference_no, r.title, r.asset_code, r.requested_by_name, r.request_type, r.current_step_label]),
      ),
    [rows, q, status],
  );

  function closeForm() {
    setShowForm(false);
    if (newType) setParams({}, { replace: true });
  }

  return (
    <div>
      <PageHeader
        title="Approvals"
        subtitle="Purchase and disposal requests move through the approval chain an Admin sets."
        actions={
          canWrite('approvals') ? (
            <button type="button" className="btn primary" onClick={() => setShowForm(true)}>
              New request
            </button>
          ) : undefined
        }
      />
      {error ? <div className="alert error">{error}</div> : null}

      <div className="settings-tabs" role="tablist" aria-label="Approval lists">
        <button type="button" role="tab" aria-selected={tab === 'waiting'} className={tab === 'waiting' ? 'active' : ''} onClick={() => setTab('waiting')}>
          Waiting for me{counts.waiting ? <span className="count-pill">{counts.waiting}</span> : null}
        </button>
        <button type="button" role="tab" aria-selected={tab === 'mine'} className={tab === 'mine' ? 'active' : ''} onClick={() => setTab('mine')}>
          My requests
        </button>
        {canRead('approvals') ? (
          <button type="button" role="tab" aria-selected={tab === 'all'} className={tab === 'all' ? 'active' : ''} onClick={() => setTab('all')}>
            All requests
          </button>
        ) : null}
      </div>

      <div className="toolbar filters">
        <SearchBar value={q} onChange={setQ} placeholder="Search reference, title, asset, requester" />
        {tab !== 'waiting' ? (
          <select value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Status">
            <option value="">Any status</option>
            {['DRAFT', 'PENDING', 'SENT_BACK', 'APPROVED', 'REJECTED', 'CANCELLED', 'COMPLETED'].map((s) => (
              <option key={s} value={s}>
                {s.replace('_', ' ').toLowerCase().replace(/^\w/, (c) => c.toUpperCase())}
              </option>
            ))}
          </select>
        ) : null}
      </div>

      <section className="panel">
        <div className="table-scroll">
          <table className="audit-table">
            <thead>
              <tr>
                <th>Reference</th>
                <th>Type</th>
                <th>Title</th>
                <th>Asset</th>
                <th>Amount</th>
                <th>Requester</th>
                <th>Submitted</th>
                <th>Stage</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              {rows === null ? (
                <tr>
                  <td colSpan={9} className="muted">
                    Loading…
                  </td>
                </tr>
              ) : visible.length === 0 ? (
                <tr>
                  <td colSpan={9} className="muted">
                    {tab === 'waiting' ? 'Nothing is waiting for your approval.' : 'No requests found.'}
                  </td>
                </tr>
              ) : (
                visible.map((r) => (
                  <tr key={r.id} className="audit-row" onClick={() => navigate(`/approvals/${r.id}`)}>
                    <td className="nowrap">
                      <Link to={`/approvals/${r.id}`} onClick={(e) => e.stopPropagation()}>
                        {r.reference_no}
                      </Link>
                    </td>
                    <td>{SHORT_TYPE[r.request_type] ?? r.request_type}</td>
                    <td>{r.title}</td>
                    <td>{r.asset_code || '—'}</td>
                    <td className="nowrap">{approvalAmount(r.quoted_amount ?? r.estimated_cost, r.currency)}</td>
                    <td>{r.requested_by_name}{r.department ? <small className="muted"> · {r.department}</small> : null}</td>
                    <td className="nowrap">{r.submitted_at ? formatDisplayDateTime(r.submitted_at) : '—'}</td>
                    <td>{r.current_step_label || '—'}</td>
                    <td>
                      <StatusBadge status={r.status} />
                      {r.stage_label && ['QUOTING', 'ORDER_PENDING', 'ORDERED'].includes(r.stage) ? (
                        <small className="muted"> {r.stage_label}</small>
                      ) : null}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </section>

      {showForm ? (
        <ApprovalRequestForm
          defaults={{ request_type: newType ?? undefined, asset_id: newAsset ? Number(newAsset) : undefined }}
          onClose={closeForm}
          onSaved={(row) => {
            closeForm();
            notify(row.status === 'PENDING' ? `${row.reference_no} submitted for approval.` : `${row.reference_no} saved as a draft.`);
            navigate(`/approvals/${row.id}`);
          }}
        />
      ) : null}
    </div>
  );
}
