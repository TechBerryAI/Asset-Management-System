import { useEffect, useState } from 'react';
import { api } from '../../api/client';
import { formatIstDateTime } from '../../format';
import { useNotice } from '../../notice/NoticeContext';
import type { IntegrationEventRow, TasqberrySettings } from '../../types';
import StatusBadge from '../StatusBadge';

const AM_STATUSES: [string, string][] = [
  ['NEW', 'New'],
  ['UNDER_DIAGNOSIS', 'Under diagnosis'],
  ['SENT_TO_VENDOR', 'Sent to vendor'],
  ['IN_REPAIR', 'In repair'],
  ['WAITING_APPROVAL', 'Waiting for approval'],
  ['RESOLVED', 'Resolved'],
  ['CLOSED', 'Closed'],
];
const TQ_STATUSES = ['OPEN', 'IN_PROGRESS', 'ON_HOLD', 'COMPLETED'];

/** TasQBerry connection, status mapping, sync history and retries (plan item 1). Admins only. */
export default function IntegrationPanel() {
  const { notify } = useNotice();
  const [values, setValues] = useState<TasqberrySettings | null>(null);
  const [events, setEvents] = useState<IntegrationEventRow[] | null>(null);
  const [filter, setFilter] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  function loadEvents(status = filter) {
    setEvents(null);
    api<IntegrationEventRow[]>(`/api/integrations/events?system=TASQBERRY${status ? `&status=${status}` : ''}`)
      .then(setEvents)
      .catch(() => setEvents([]));
  }

  useEffect(() => {
    api<TasqberrySettings>('/api/integrations/tasqberry/settings')
      .then(setValues)
      .catch((err) => setError(err instanceof Error ? err.message : 'Could not load'));
    loadEvents('');
    // Load once.
    // oxlint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function save() {
    if (!values) return;
    setBusy(true);
    setError('');
    try {
      const { webhook_secret_set: _a, api_token_set: _b, outbound_ready: _c, webhook_path: _d, ...body } = values;
      setValues(await api<TasqberrySettings>('/api/integrations/tasqberry/settings', { method: 'PUT', body: JSON.stringify(body) }));
      notify('TasQBerry settings saved.');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not save');
    } finally {
      setBusy(false);
    }
  }

  async function test() {
    setBusy(true);
    setError('');
    try {
      const result = await api<{ ok: boolean; error: string | null; status_code: number | null; elapsed_ms: number }>(
        '/api/integrations/tasqberry/test',
        { method: 'POST' },
      );
      if (result.ok) notify(`TasQBerry answered in ${result.elapsed_ms} ms.`);
      else setError(`Connection test failed: ${result.error}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Test failed');
    } finally {
      setBusy(false);
    }
  }

  async function retry(event: IntegrationEventRow) {
    try {
      const row = await api<IntegrationEventRow>(`/api/integrations/events/${event.id}/retry`, { method: 'POST' });
      notify(row.status === 'SENT' ? 'Update sent to TasQBerry.' : `Not sent: ${row.last_error ?? row.status}`);
      loadEvents();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Retry failed');
    }
  }

  return (
    <section className="panel">
      <h2>TasQBerry integration</h2>
      <p className="muted">
        TasQBerry sends asset issues to <code>{values?.webhook_path ?? '/api/integrations/tasqberry/events'}</code>, signed
        with the shared secret. Status changes made here are sent back. Secrets are set in <code>backend/.env</code>
        (TASQBERRY_WEBHOOK_SECRET, TASQBERRY_API_TOKEN).
      </p>
      {error ? <div className="alert error">{error}</div> : null}
      {!values ? (
        <p className="muted">Loading…</p>
      ) : (
        <>
          <div className="integration-status">
            <span className={`badge ${values.enabled ? 'badge-green' : 'badge-slate'}`}>{values.enabled ? 'Switched on' : 'Switched off'}</span>
            <span className={`badge ${values.webhook_secret_set ? 'badge-green' : 'badge-amber'}`}>
              {values.webhook_secret_set ? 'Webhook secret set' : 'Webhook secret missing'}
            </span>
            <span className={`badge ${values.outbound_ready ? 'badge-green' : 'badge-amber'}`}>
              {values.outbound_ready ? 'Status updates are sent' : 'Status updates are held'}
            </span>
          </div>
          <div className="form-grid">
            <label className="checkbox">
              <input type="checkbox" checked={values.enabled} onChange={(e) => setValues({ ...values, enabled: e.target.checked })} />
              Accept tickets from TasQBerry
            </label>
            <label>
              TasQBerry URL
              <input value={values.base_url} placeholder="https://tasqberry.example.com" onChange={(e) => setValues({ ...values, base_url: e.target.value })} />
            </label>
            <label>
              Status update path (to be agreed with TasQBerry)
              <input value={values.status_path} placeholder="/api/integrations/asset-management/status" onChange={(e) => setValues({ ...values, status_path: e.target.value })} />
            </label>
            <label>
              Health check path
              <input value={values.health_path} onChange={(e) => setValues({ ...values, health_path: e.target.value })} />
            </label>
            <label>
              Timeout (seconds)
              <input type="number" min={2} max={60} value={values.timeout_seconds} onChange={(e) => setValues({ ...values, timeout_seconds: Number(e.target.value) })} />
            </label>
            <label>
              Attempts before an update fails
              <input type="number" min={1} max={10} value={values.max_attempts} onChange={(e) => setValues({ ...values, max_attempts: Number(e.target.value) })} />
            </label>
          </div>
          <table className="settings-access-table">
            <thead>
              <tr>
                <th>Status here</th>
                <th>Shown in TasQBerry as</th>
              </tr>
            </thead>
            <tbody>
              {AM_STATUSES.map(([key, label]) => (
                <tr key={key}>
                  <td>{label}</td>
                  <td>
                    <select
                      aria-label={`${label} in TasQBerry`}
                      value={values.status_map[key]}
                      onChange={(e) => setValues({ ...values, status_map: { ...values.status_map, [key]: e.target.value } })}
                    >
                      {TQ_STATUSES.map((s) => (
                        <option key={s} value={s}>
                          {s.replace('_', ' ')}
                        </option>
                      ))}
                    </select>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <div className="form-actions">
            <button type="button" className="btn primary" disabled={busy} onClick={() => void save()}>
              Save TasQBerry settings
            </button>
            <button type="button" className="btn" disabled={busy || !values.base_url} onClick={() => void test()}>
              Test connection
            </button>
          </div>
        </>
      )}

      <div className="panel-toolbar">
        <h3>Sync history</h3>
        <select
          aria-label="Show events"
          value={filter}
          onChange={(e) => {
            setFilter(e.target.value);
            loadEvents(e.target.value);
          }}
        >
          <option value="">All</option>
          <option value="FAILED">Failed</option>
          <option value="HELD">Held</option>
          <option value="REJECTED">Rejected</option>
          <option value="QUEUED">Queued</option>
        </select>
      </div>
      <div className="table-scroll">
        <table className="audit-table">
          <thead>
            <tr>
              <th>Time (IST)</th>
              <th>Direction</th>
              <th>Event</th>
              <th>TasQBerry ticket</th>
              <th>Status</th>
              <th>Attempts</th>
              <th>Error</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {events === null ? (
              <tr>
                <td colSpan={8} className="muted">
                  Loading…
                </td>
              </tr>
            ) : events.length === 0 ? (
              <tr>
                <td colSpan={8} className="muted">
                  No events.
                </td>
              </tr>
            ) : (
              events.map((e) => (
                <tr key={e.id}>
                  <td className="nowrap">{formatIstDateTime(e.created_at).replace(' IST', '')}</td>
                  <td>{e.direction === 'IN' ? 'From TasQBerry' : 'To TasQBerry'}</td>
                  <td>{e.event_type}</td>
                  <td>{e.external_ticket_id || '—'}</td>
                  <td>
                    <StatusBadge status={e.status === 'REJECTED' ? 'REJECTED_EVENT' : e.status} label={e.status.charAt(0) + e.status.slice(1).toLowerCase()} />
                  </td>
                  <td>{e.attempts}</td>
                  <td className="audit-summary">{e.last_error || '—'}</td>
                  <td>
                    {e.direction === 'OUT' && ['FAILED', 'HELD'].includes(e.status) ? (
                      <button type="button" className="btn compact" onClick={() => void retry(e)}>
                        Retry
                      </button>
                    ) : null}
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </section>
  );
}
