import { Fragment, useEffect, useState, type FormEvent } from 'react';
import { Link } from 'react-router-dom';
import { api, downloadFile } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import { ChangeList } from '../components/AuditTimeline';
import { sourceLabel } from '../auditFormat';
import PageHeader from '../components/PageHeader';
import { formatIstDateTime } from '../format';
import type { AuditPage } from '../types';

const PAGE_SIZE = 50;

type Filters = {
  asset_code: string;
  action: string;
  entity_type: string;
  actor: string;
  source: string;
  q: string;
  date_from: string;
  date_to: string;
};

const EMPTY: Filters = {
  asset_code: '',
  action: '',
  entity_type: '',
  actor: '',
  source: '',
  q: '',
  date_from: '',
  date_to: '',
};

function queryString(filters: Filters, extra: Record<string, string | number> = {}) {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(filters)) {
    if (value.trim()) params.set(key, value.trim());
  }
  for (const [key, value] of Object.entries(extra)) params.set(key, String(value));
  return params.toString();
}

export default function AuditLog() {
  const { canRead } = useAuth();
  const [filters, setFilters] = useState<Filters>(EMPTY);
  const [applied, setApplied] = useState<Filters>(EMPTY);
  const [offset, setOffset] = useState(0);
  const [page, setPage] = useState<AuditPage | null>(null);
  const [facets, setFacets] = useState<{ actions: string[]; entity_types: string[]; sources: string[] }>({
    actions: [],
    entity_types: [],
    sources: [],
  });
  const [open, setOpen] = useState<number | null>(null);
  const [error, setError] = useState('');
  const [exporting, setExporting] = useState(false);

  useEffect(() => {
    void api<typeof facets>('/api/audit-logs/facets')
      .then(setFacets)
      .catch(() => undefined);
  }, []);

  useEffect(() => {
    setPage(null);
    void api<AuditPage>(`/api/audit-logs?${queryString(applied, { limit: PAGE_SIZE, offset })}`)
      .then((data) => {
        setPage(data);
        setError('');
      })
      .catch((err) => setError(err instanceof Error ? err.message : 'Could not load the audit log'));
  }, [applied, offset]);

  function apply(e: FormEvent) {
    e.preventDefault();
    setOffset(0);
    setApplied({ ...filters });
  }

  function reset() {
    setFilters(EMPTY);
    setApplied(EMPTY);
    setOffset(0);
  }

  async function exportExcel() {
    setExporting(true);
    try {
      await downloadFile(`/api/audit-logs/export?${queryString(applied)}`, 'audit-log.xlsx');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Export failed');
    } finally {
      setExporting(false);
    }
  }

  const set = (key: keyof Filters) => (e: { target: { value: string } }) =>
    setFilters((f) => ({ ...f, [key]: e.target.value }));

  return (
    <div>
      <PageHeader
        title="Audit log"
        subtitle="Every change to assets and related records: who, what, when, old → new value and why. Records cannot be edited or deleted. Times are IST."
        actions={
          <button type="button" className="btn" onClick={() => void exportExcel()} disabled={exporting}>
            {exporting ? 'Exporting…' : 'Export to Excel'}
          </button>
        }
      />

      <form className="panel audit-filters" onSubmit={apply}>
        <label>
          Asset code
          <input value={filters.asset_code} onChange={set('asset_code')} placeholder="AST-LAPTOP-00012" />
        </label>
        <label>
          Action
          <select value={filters.action} onChange={set('action')}>
            <option value="">Any</option>
            {facets.actions.map((a) => (
              <option key={a} value={a}>
                {a.replaceAll('_', ' ')}
              </option>
            ))}
          </select>
        </label>
        <label>
          Record
          <select value={filters.entity_type} onChange={set('entity_type')}>
            <option value="">Any</option>
            {facets.entity_types.map((t) => (
              <option key={t} value={t}>
                {t.replaceAll('_', ' ')}
              </option>
            ))}
          </select>
        </label>
        <label>
          By (name or email)
          <input value={filters.actor} onChange={set('actor')} />
        </label>
        <label>
          Source
          <select value={filters.source} onChange={set('source')}>
            <option value="">Any</option>
            {facets.sources.map((s) => (
              <option key={s} value={s}>
                {sourceLabel(s)}
              </option>
            ))}
          </select>
        </label>
        <label>
          From
          <input type="date" value={filters.date_from} onChange={set('date_from')} />
        </label>
        <label>
          To
          <input type="date" value={filters.date_to} onChange={set('date_to')} />
        </label>
        <label>
          Text
          <input value={filters.q} onChange={set('q')} placeholder="Summary, reason or reference" />
        </label>
        <div className="form-actions">
          <button className="btn primary" type="submit">
            Apply
          </button>
          <button className="btn" type="button" onClick={reset}>
            Clear
          </button>
        </div>
      </form>

      {error ? <div className="alert error">{error}</div> : null}

      <section className="panel">
        <div className="panel-toolbar">
          <h2>Records</h2>
          {page ? <span className="muted">{page.total.toLocaleString('en-IN')} found</span> : null}
        </div>
        <div className="table-scroll">
          <table className="audit-table">
            <thead>
              <tr>
                <th>Time (IST)</th>
                <th>Action</th>
                <th>Record</th>
                <th>Summary</th>
                <th>Reason</th>
                <th>By</th>
                <th>Source</th>
              </tr>
            </thead>
            <tbody>
              {!page ? (
                <tr>
                  <td colSpan={7} className="muted">
                    Loading…
                  </td>
                </tr>
              ) : page.items.length === 0 ? (
                <tr>
                  <td colSpan={7} className="muted">
                    No records match these filters.
                  </td>
                </tr>
              ) : (
                page.items.map((r) => (
                  <Fragment key={r.id}>
                    <tr
                      className={`audit-row${open === r.id ? ' is-open' : ''}`}
                      onClick={() => setOpen(open === r.id ? null : r.id)}
                    >
                      <td className="nowrap">{formatIstDateTime(r.created_at).replace(' IST', '')}</td>
                      <td>
                        <button
                          type="button"
                          className="link-btn"
                          aria-expanded={open === r.id}
                          onClick={(e) => {
                            e.stopPropagation();
                            setOpen(open === r.id ? null : r.id);
                          }}
                        >
                          {r.action.replaceAll('_', ' ')}
                        </button>
                      </td>
                      <td>
                        {r.asset_code && canRead('assets') ? (
                          <Link to={`/assets/${r.asset_id}`} onClick={(e) => e.stopPropagation()}>
                            {r.asset_code}
                          </Link>
                        ) : (
                          `${r.entity_type.replaceAll('_', ' ')}${r.entity_id != null ? ` #${r.entity_id}` : ''}`
                        )}
                      </td>
                      <td className="audit-summary">{r.summary || '—'}</td>
                      <td>{r.reason || '—'}</td>
                      <td>{r.actor_name || 'System'}</td>
                      <td>{sourceLabel(r.source)}</td>
                    </tr>
                    {open === r.id ? (
                      <tr className="audit-detail">
                        <td colSpan={7}>
                          {r.changes.length ? (
                            <ChangeList changes={r.changes} limit={200} />
                          ) : (
                            <p className="muted">No field-level changes recorded for this entry.</p>
                          )}
                          <p className="muted">
                            {r.actor_email ? `Signed in as ${r.actor_email}. ` : ''}
                            {r.reference_no ? `Reference ${r.reference_no}. ` : ''}
                            Audit record #{r.id}.
                          </p>
                        </td>
                      </tr>
                    ) : null}
                  </Fragment>
                ))
              )}
            </tbody>
          </table>
        </div>
        {page && page.total > PAGE_SIZE ? (
          <div className="pager">
            <button
              type="button"
              className="btn compact"
              disabled={offset === 0}
              onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}
            >
              Previous
            </button>
            <span className="muted">
              {offset + 1}–{Math.min(offset + PAGE_SIZE, page.total)} of {page.total.toLocaleString('en-IN')}
            </span>
            <button
              type="button"
              className="btn compact"
              disabled={offset + PAGE_SIZE >= page.total}
              onClick={() => setOffset(offset + PAGE_SIZE)}
            >
              Next
            </button>
          </div>
        ) : null}
      </section>
    </div>
  );
}
