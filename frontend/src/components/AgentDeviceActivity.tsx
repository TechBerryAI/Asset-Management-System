import { useEffect, useMemo, useState } from 'react';
import { api } from '../api/client';
import StatusBadge from './StatusBadge';
import { formatDisplayDateTime } from '../format';
import type { AgentActivityEvent } from '../types';

const ACTIVITY_PAGE = 15;

const CATEGORIES = [
  { value: '', label: 'All categories' },
  { value: 'registration', label: 'Registration' },
  { value: 'credential', label: 'Credential' },
  { value: 'admin', label: 'Administration' },
  { value: 'assignment', label: 'Assignment' },
  { value: 'location', label: 'Location' },
  { value: 'information', label: 'Other' },
];

type ActivityPage = {
  items: AgentActivityEvent[];
  total: number;
  limit: number;
  offset: number;
};

function startOfLocalDay(d: Date) {
  return new Date(d.getFullYear(), d.getMonth(), d.getDate());
}

function groupLabel(iso: string, now = new Date()): string {
  const when = new Date(iso);
  if (Number.isNaN(when.getTime())) return 'Older';
  const today = startOfLocalDay(now);
  const yesterday = new Date(today);
  yesterday.setDate(today.getDate() - 1);
  const weekAgo = new Date(today);
  weekAgo.setDate(today.getDate() - 6);
  const day = startOfLocalDay(when);
  if (day.getTime() === today.getTime()) return 'Today';
  if (day.getTime() === yesterday.getTime()) return 'Yesterday';
  if (day >= weekAgo) return 'Earlier this week';
  return 'Older';
}

function iconClass(category: string | undefined) {
  const cat = (category || 'information').toLowerCase();
  if (cat === 'registration') return 'is-registration';
  if (cat === 'credential') return 'is-credential';
  if (cat === 'assignment') return 'is-assignment';
  if (cat === 'location') return 'is-location';
  if (cat === 'admin') return 'is-admin';
  return 'is-info';
}

function severityStatus(severity: string | undefined) {
  switch ((severity || 'info').toLowerCase()) {
    case 'success':
      return 'HEALTHY';
    case 'warning':
      return 'ATTENTION';
    case 'error':
      return 'CRITICAL';
    case 'neutral':
      return 'NONE';
    default:
      return 'UPDATED';
  }
}

export default function AgentDeviceActivity({ deviceId }: { deviceId: string }) {
  const [items, setItems] = useState<AgentActivityEvent[]>([]);
  const [total, setTotal] = useState(0);
  const [offset, setOffset] = useState(0);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const [qDraft, setQDraft] = useState('');
  const [q, setQ] = useState('');
  const [category, setCategory] = useState('');
  const [dateFrom, setDateFrom] = useState('');
  const [dateTo, setDateTo] = useState('');
  const [expanded, setExpanded] = useState<Record<number, boolean>>({});
  const [filtersOpen, setFiltersOpen] = useState(false);

  async function load(nextOffset: number, append: boolean) {
    setLoading(true);
    setError('');
    try {
      const params = new URLSearchParams();
      params.set('limit', String(ACTIVITY_PAGE));
      params.set('offset', String(nextOffset));
      if (q.trim()) params.set('q', q.trim());
      if (category) params.set('category', category);
      if (dateFrom) params.set('date_from', new Date(dateFrom).toISOString());
      if (dateTo) {
        const end = new Date(dateTo);
        end.setHours(23, 59, 59, 999);
        params.set('date_to', end.toISOString());
      }
      const page = await api<ActivityPage>(
        `/api/agent/devices/${deviceId}/activity?${params}`,
      );
      setTotal(page.total);
      setOffset(page.offset);
      setItems((prev) => (append ? [...prev, ...page.items] : page.items));
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load activity');
      if (!append) setItems([]);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void load(0, false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [deviceId, q, category, dateFrom, dateTo]);

  const grouped = useMemo(() => {
    const order = ['Today', 'Yesterday', 'Earlier this week', 'Older'];
    const buckets = new Map<string, AgentActivityEvent[]>();
    for (const label of order) buckets.set(label, []);
    for (const event of items) {
      const label = groupLabel(event.created_at);
      buckets.get(label)!.push(event);
    }
    return order
      .map((label) => ({ label, events: buckets.get(label) || [] }))
      .filter((g) => g.events.length > 0);
  }, [items]);

  const showing = items.length;

  return (
    <section className="panel agent-activity-panel">
      <div className="panel-toolbar agent-activity-header">
        <div>
          <h2>Device activity</h2>
          <p className="muted agent-help">
            Recent registration, connectivity, location and administrative events.
          </p>
          <p className="agent-activity-count">
            {total} event{total === 1 ? '' : 's'}
            {total > 0 ? ` · Showing ${showing}` : ''}
          </p>
        </div>
        <button
          type="button"
          className="btn"
          onClick={() => setFiltersOpen((v) => !v)}
        >
          {filtersOpen ? 'Hide filters' : 'Filters'}
        </button>
      </div>

      {filtersOpen ? (
        <div className="agent-filters agent-activity-filters">
          <label>
            Search
            <input
              type="search"
              value={qDraft}
              placeholder="Action or actor"
              onChange={(e) => setQDraft(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') setQ(qDraft);
              }}
            />
          </label>
          <label>
            Category
            <select value={category} onChange={(e) => setCategory(e.target.value)}>
              {CATEGORIES.map((c) => (
                <option key={c.value || 'all'} value={c.value}>
                  {c.label}
                </option>
              ))}
            </select>
          </label>
          <label>
            From
            <input type="date" value={dateFrom} onChange={(e) => setDateFrom(e.target.value)} />
          </label>
          <label>
            To
            <input type="date" value={dateTo} onChange={(e) => setDateTo(e.target.value)} />
          </label>
          <button type="button" className="btn" onClick={() => setQ(qDraft)}>
            Apply
          </button>
        </div>
      ) : null}

      {error ? <div className="alert error">{error}</div> : null}
      {loading && items.length === 0 ? <p className="muted">Loading activity…</p> : null}
      {!loading && items.length === 0 ? (
        <p className="muted">No activity events match these filters.</p>
      ) : null}

      <div className="agent-activity-timeline">
        {grouped.map((group) => (
          <div key={group.label} className="agent-activity-group">
            <h3 className="agent-activity-group-label">{group.label}</h3>
            <ol>
              {group.events.map((event) => {
                const open = Boolean(expanded[event.id]);
                const title = event.title || event.description;
                return (
                  <li key={event.id} className={`agent-activity-item severity-${event.severity || 'info'}`}>
                    <span
                      className={`agent-activity-icon ${iconClass(event.category)}`}
                      aria-hidden
                    />
                    <div className="agent-activity-body">
                      <div className="agent-activity-top">
                        <strong>{title}</strong>
                        <StatusBadge
                          status={severityStatus(event.severity)}
                          label={(event.severity || 'info').replaceAll('_', ' ')}
                        />
                      </div>
                      <p className={`agent-activity-desc${open ? ' is-open' : ''}`}>
                        {event.description}
                      </p>
                      <div className="agent-activity-meta muted">
                        <time dateTime={event.created_at}>
                          {formatDisplayDateTime(event.created_at)}
                        </time>
                        {event.actor_email ? <span>· {event.actor_email}</span> : null}
                      </div>
                      <button
                        type="button"
                        className="btn compact"
                        onClick={() =>
                          setExpanded((prev) => ({ ...prev, [event.id]: !prev[event.id] }))
                        }
                      >
                        {open ? 'Hide details' : 'Expand details'}
                      </button>
                      {open ? (
                        <dl className="agent-activity-details">
                          <div>
                            <dt>Action</dt>
                            <dd>
                              <code>{event.action}</code>
                            </dd>
                          </div>
                          <div>
                            <dt>Category</dt>
                            <dd>{event.category || '—'}</dd>
                          </div>
                          <div>
                            <dt>Result</dt>
                            <dd>{event.result}</dd>
                          </div>
                          <div>
                            <dt>Target</dt>
                            <dd>
                              <code>{event.target || '—'}</code>
                            </dd>
                          </div>
                          {event.details && Object.keys(event.details).length > 0 ? (
                            <div>
                              <dt>Metadata</dt>
                              <dd>
                                <code>{JSON.stringify(event.details)}</code>
                              </dd>
                            </div>
                          ) : null}
                        </dl>
                      ) : null}
                    </div>
                  </li>
                );
              })}
            </ol>
          </div>
        ))}
      </div>

      {showing < total ? (
        <div className="form-actions" style={{ marginTop: '0.85rem' }}>
          <button
            type="button"
            className="btn"
            disabled={loading}
            onClick={() => void load(offset + ACTIVITY_PAGE, true)}
          >
            {loading ? 'Loading…' : 'Load more'}
          </button>
        </div>
      ) : null}
    </section>
  );
}
