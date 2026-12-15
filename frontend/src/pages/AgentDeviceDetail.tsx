import { useEffect, useMemo, useRef, useState } from 'react';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { api, downloadFile } from '../api/client';
import AgentMap, { isValidCoord } from '../components/AgentMap';
import ConfirmDialog from '../components/ConfirmDialog';
import PageHeader from '../components/PageHeader';
import StatusBadge from '../components/StatusBadge';
import { formatDisplayDateTime, formatRelativeTime } from '../format';
import { useAgentDeviceStream } from '../hooks/useAgentDeviceStream';
import { useNotice } from '../notice/NoticeContext';
import type {
  AgentActivityEvent,
  AgentActivityPage,
  AgentDevice,
  AgentLocationHistoryPage,
  AgentLocationPoint,
} from '../types';

type ConfirmKind = 'disable' | 'deregister' | 'delete' | null;

const HISTORY_LIMIT = 100;

function windowsPermissionLabel(status: string | null | undefined) {
  if (!status) return 'Unknown';
  const key = status.replace(/[_-]/g, '').toLowerCase();
  if (key === 'allowed') return 'Allowed';
  if (key === 'denied') return 'Denied';
  if (key === 'disabled') return 'Disabled';
  if (key === 'unavailable') return 'Unavailable';
  if (key === 'notauthorised' || key === 'notauthorized' || key === 'blocked') return 'Consent required';
  if (key === 'notdetermined') return 'Not determined';
  return status;
}

function isSharingOff(d: AgentDevice): boolean {
  if (d.policy && !d.policy.location_reporting_enabled) return true;
  if (d.location_health === 'disabled_by_policy') return true;
  if (d.location_health === 'consent_required') return true;
  if (d.location_health === 'waiting_for_permission') return true;
  const key = (d.location_status || '').replace(/[_-]/g, '').toLowerCase();
  return ['denied', 'disabled', 'unavailable', 'notauthorised', 'notauthorized', 'blocked'].includes(
    key,
  );
}

/** Precedence: Sharing off > Offline > Live > Stale */
function headerStatus(d: AgentDevice): { status: string; label: string } {
  if (isSharingOff(d)) return { status: 'sharing_off', label: 'Sharing off' };
  if (d.registration_status !== 'registered' || d.presence === 'offline') {
    return { status: 'offline', label: 'Offline' };
  }
  if (d.location_is_stale || d.presence === 'stale') {
    return { status: 'stale', label: 'Stale' };
  }
  return { status: 'live', label: 'Live' };
}

function policyLabel(d: AgentDevice): string {
  if (!d.policy) return '—';
  if (!d.policy.location_reporting_enabled) return 'Disabled';
  const mode = d.policy.location_mode === 'realtime' ? 'Realtime' : 'Periodic';
  return `${mode} · every ${d.policy.location_interval_minutes} min`;
}

function warningMessages(d: AgentDevice): string[] {
  const warnings: string[] = [];
  if (d.credential_status && d.credential_status !== 'valid') {
    warnings.push(`Credential is ${d.credential_status}.`);
  }
  const perm = (d.location_status || '').replace(/[_-]/g, '').toLowerCase();
  if (perm === 'denied') warnings.push('Windows location permission is denied.');
  if (d.location_health === 'consent_required' || perm === 'notauthorised' || perm === 'blocked') {
    warnings.push('Employee consent is required or withdrawn.');
  }
  if (d.serial_matches_asset === false) warnings.push('Reported serial does not match the asset.');
  if ((d.pending_event_count ?? 0) > 0) {
    warnings.push(`${d.pending_event_count} pending sync event(s).`);
  }
  return warnings;
}

function roundCoord(n: number) {
  return n.toFixed(5);
}

export default function AgentDeviceDetail() {
  const { deviceId } = useParams();
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const { notify } = useNotice();
  const [device, setDevice] = useState<AgentDevice | null>(null);
  const [history, setHistory] = useState<AgentLocationPoint[]>([]);
  const [events, setEvents] = useState<AgentActivityEvent[]>([]);
  const [eventsTotal, setEventsTotal] = useState(0);
  const [error, setError] = useState('');
  const [dateFrom, setDateFrom] = useState('');
  const [dateTo, setDateTo] = useState('');
  const [busy, setBusy] = useState(false);
  const [confirm, setConfirm] = useState<ConfirmKind>(null);
  const [selectedPoint, setSelectedPoint] = useState<AgentLocationPoint | null>(null);
  const [menuOpen, setMenuOpen] = useState(false);
  const [showFullAudit, setShowFullAudit] = useState(searchParams.get('audit') === '1');
  const menuRef = useRef<HTMLDivElement>(null);
  const historyAuditedForRange = useRef<string>('');

  async function loadDevice() {
    if (!deviceId) return;
    const detail = await api<AgentDevice>(`/api/agent/devices/${deviceId}`);
    setDevice(detail);
  }

  async function loadHistory(options?: { recordView?: boolean }) {
    if (!deviceId) return;
    const params = new URLSearchParams();
    params.set('limit', String(HISTORY_LIMIT));
    params.set('offset', '0');
    if (dateFrom) params.set('date_from', new Date(dateFrom).toISOString());
    if (dateTo) {
      const end = new Date(dateTo);
      end.setHours(23, 59, 59, 999);
      params.set('date_to', end.toISOString());
    }
    const rangeKey = `${dateFrom}|${dateTo}`;
    const shouldAudit =
      options?.recordView === true ||
      (options?.recordView !== false && historyAuditedForRange.current !== rangeKey);
    if (shouldAudit) {
      params.set('record_view', 'true');
      historyAuditedForRange.current = rangeKey;
    }
    const page = await api<AgentLocationHistoryPage>(
      `/api/agent/devices/${deviceId}/location-history?${params}`,
    );
    setHistory(page.items);
  }

  async function loadEvents(limit = 5) {
    if (!deviceId) return;
    const page = await api<AgentActivityPage>(
      `/api/agent/devices/${deviceId}/activity?limit=${limit}&offset=0&meaningful_only=true`,
    );
    setEvents(page.items);
    setEventsTotal(page.total);
  }

  useEffect(() => {
    if (!deviceId) return;
    void Promise.all([loadDevice(), loadHistory({ recordView: true }), loadEvents(showFullAudit ? 100 : 5)])
      .then(() => setError(''))
      .catch((e) => setError(e instanceof Error ? e.message : 'Failed to load'));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [deviceId]);

  useEffect(() => {
    if (!deviceId) return;
    void loadHistory({ recordView: true }).catch((e) =>
      setError(e instanceof Error ? e.message : 'History failed'),
    );
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [dateFrom, dateTo]);

  // No 20s silent refresh — SSE delivers live updates.
  useAgentDeviceStream(deviceId, (next) => {
    setDevice(next);
  });

  useEffect(() => {
    function onDocClick(e: MouseEvent) {
      if (!menuRef.current?.contains(e.target as Node)) setMenuOpen(false);
    }
    document.addEventListener('click', onDocClick);
    return () => document.removeEventListener('click', onDocClick);
  }, []);

  const hasLocation = Boolean(
    device && isValidCoord(device.last_latitude, device.last_longitude),
  );

  const mapDevices = useMemo(() => {
    if (!device || !hasLocation) return [];
    if (selectedPoint) {
      return [
        {
          ...device,
          last_latitude: selectedPoint.latitude,
          last_longitude: selectedPoint.longitude,
          last_accuracy_meters: selectedPoint.accuracy_meters,
          last_location_at: selectedPoint.recorded_at,
          last_location_source: selectedPoint.source,
          location_is_stale: selectedPoint.is_stale,
        },
      ];
    }
    return [device];
  }, [device, hasLocation, selectedPoint]);

  async function runAction(path: string, label: string) {
    if (!deviceId) return;
    setBusy(true);
    setError('');
    try {
      const next = await api<AgentDevice>(`/api/agent/devices/${deviceId}/${path}`, {
        method: 'POST',
      });
      setDevice(next);
      notify(label);
      await loadEvents(showFullAudit ? 100 : 5);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Action failed');
    } finally {
      setBusy(false);
      setConfirm(null);
      setMenuOpen(false);
    }
  }

  async function deleteDevice() {
    if (!deviceId || !device) return;
    setBusy(true);
    setError('');
    try {
      await api(`/api/agent/devices/${deviceId}`, { method: 'DELETE' });
      notify(`Deleted agent device ${device.hostname}`);
      navigate('/agent-tracking');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not delete device');
      setBusy(false);
      setConfirm(null);
      setMenuOpen(false);
    }
  }

  async function exportCsv() {
    if (!deviceId) return;
    setBusy(true);
    try {
      const params = new URLSearchParams();
      if (dateFrom) params.set('date_from', new Date(dateFrom).toISOString());
      if (dateTo) {
        const end = new Date(dateTo);
        end.setHours(23, 59, 59, 999);
        params.set('date_to', end.toISOString());
      }
      const qs = params.toString() ? `?${params}` : '';
      await downloadFile(
        `/api/agent/devices/${deviceId}/location-history/export${qs}`,
        `agent-location-${deviceId.slice(0, 8)}.csv`,
      );
      notify('Location history CSV exported');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Export failed');
    } finally {
      setBusy(false);
    }
  }

  async function copyDeviceId() {
    if (!device) return;
    try {
      await navigator.clipboard.writeText(device.server_device_id);
      notify('Device ID copied');
    } catch {
      setError('Could not copy device ID');
    }
    setMenuOpen(false);
  }

  if (error && !device) return <div className="alert error">{error}</div>;
  if (!device) return <p className="muted">Loading device…</p>;

  const badge = headerStatus(device);
  const sharingOff = isSharingOff(device);
  const warnings = warningMessages(device);
  const modelLabel =
    [device.manufacturer, device.model].filter(Boolean).join(' ') || '—';
  const osLabel = [device.os_edition, device.os_version].filter(Boolean).join(' ') || '—';
  const captionPoint = selectedPoint || (hasLocation ? {
    source: device.last_location_source,
    accuracy_meters: device.last_accuracy_meters,
    recorded_at: device.last_location_at,
  } : null);

  return (
    <div className="agent-device-console agent-device-simple">
      <PageHeader
        title={device.hostname}
        subtitle={
          <span className="agent-device-header-meta">
            {device.asset_id && device.asset_code ? (
              <Link to={`/assets/${device.asset_id}`}>{device.asset_code}</Link>
            ) : (
              <span className="muted">Unlinked</span>
            )}
            <StatusBadge status={badge.status} label={badge.label} />
            <span
              className="muted"
              title={formatDisplayDateTime(device.last_seen_at || device.last_heartbeat_at)}
            >
              Last seen {formatRelativeTime(device.last_seen_at || device.last_heartbeat_at)}
            </span>
          </span>
        }
        actions={
          <div className="form-actions agent-header-actions">
            <div className="agent-actions-menu" ref={menuRef}>
              <button
                type="button"
                className="btn"
                aria-haspopup="menu"
                aria-expanded={menuOpen}
                onClick={() => setMenuOpen((v) => !v)}
              >
                ⋯
              </button>
              {menuOpen ? (
                <div className="agent-actions-dropdown" role="menu">
                  <button type="button" role="menuitem" onClick={() => void copyDeviceId()}>
                    Copy device ID
                  </button>
                  <button
                    type="button"
                    role="menuitem"
                    disabled={busy || device.registration_status === 'disabled'}
                    onClick={() => {
                      setMenuOpen(false);
                      setConfirm('disable');
                    }}
                  >
                    Disable device
                  </button>
                  <button
                    type="button"
                    role="menuitem"
                    disabled={busy || device.registration_status === 'deregistered'}
                    onClick={() => {
                      setMenuOpen(false);
                      setConfirm('deregister');
                    }}
                  >
                    Deregister device
                  </button>
                  <button
                    type="button"
                    role="menuitem"
                    disabled={busy}
                    onClick={() => {
                      setMenuOpen(false);
                      setConfirm('delete');
                    }}
                  >
                    Delete device
                  </button>
                </div>
              ) : null}
            </div>
            <Link className="btn" to="/agent-tracking">
              Back
            </Link>
          </div>
        }
      />
      {error ? <div className="alert error">{error}</div> : null}

      <section className="panel agent-summary-card">
        <div className="agent-summary-grid">
          <div>
            <h3 className="agent-section-kicker">Employee</h3>
            <dl className="detail-list">
              <div>
                <dt>Name</dt>
                <dd>
                  {device.employee_id && device.employee_name ? (
                    <Link to={`/employees/${device.employee_id}`}>{device.employee_name}</Link>
                  ) : (
                    '—'
                  )}
                </dd>
              </div>
              <div>
                <dt>Employee ID</dt>
                <dd>{device.employee_code || '—'}</dd>
              </div>
              <div>
                <dt>Department</dt>
                <dd>{device.employee_department || '—'}</dd>
              </div>
            </dl>
          </div>
          <div>
            <h3 className="agent-section-kicker">Asset</h3>
            <dl className="detail-list">
              <div>
                <dt>Model</dt>
                <dd>{modelLabel}</dd>
              </div>
              <div>
                <dt>Serial</dt>
                <dd>
                  {device.reported_serial || '—'}
                  {device.serial_matches_asset === true ? (
                    <span className="agent-serial-ok" title="Matches asset">
                      {' '}
                      ✓
                    </span>
                  ) : null}
                </dd>
              </div>
            </dl>
          </div>
          <div>
            <h3 className="agent-section-kicker">Agent</h3>
            <dl className="detail-list">
              <div>
                <dt>Agent version</dt>
                <dd>{device.agent_version || '—'}</dd>
              </div>
              <div>
                <dt>OS</dt>
                <dd>{osLabel}</dd>
              </div>
            </dl>
          </div>
          <div>
            <h3 className="agent-section-kicker">Location sharing</h3>
            <dl className="detail-list">
              <div>
                <dt>Consent notice</dt>
                <dd>
                  {device.consent_notice_version != null
                    ? `v${device.consent_notice_version}`
                    : '—'}
                </dd>
              </div>
              <div>
                <dt>Policy</dt>
                <dd>{policyLabel(device)}</dd>
              </div>
              <div>
                <dt>Windows permission</dt>
                <dd>{windowsPermissionLabel(device.location_status)}</dd>
              </div>
            </dl>
          </div>
        </div>
        {warnings.length > 0 ? (
          <div className="agent-warning-row" role="status">
            {warnings.map((w) => (
              <p key={w}>{w}</p>
            ))}
          </div>
        ) : null}
      </section>

      <section className="panel">
        <h2>Location map</h2>
        <AgentMap
          mode="device"
          devices={mapDevices}
          history={history}
          selectedEventId={selectedPoint?.event_id}
          sharingOff={sharingOff}
          emptyTitle="No valid location"
          emptyMessage={device.location_empty_reason || undefined}
          height={420}
        />
        {captionPoint && !sharingOff && hasLocation ? (
          <p className="agent-map-caption muted">
            {captionPoint.source || 'Unknown'}
            {captionPoint.accuracy_meters != null
              ? ` · ±${Math.round(captionPoint.accuracy_meters)} m`
              : ''}
            {captionPoint.recorded_at
              ? ` · recorded ${formatDisplayDateTime(captionPoint.recorded_at)}`
              : ''}
          </p>
        ) : null}
        {selectedPoint ? (
          <div className="form-actions" style={{ marginTop: '0.5rem' }}>
            <button type="button" className="btn compact" onClick={() => setSelectedPoint(null)}>
              Clear selected history point
            </button>
          </div>
        ) : null}
      </section>

      <section className="panel">
        <div className="panel-toolbar">
          <h2>Location history</h2>
          <div className="agent-filters">
            <label>
              From
              <input type="date" value={dateFrom} onChange={(e) => setDateFrom(e.target.value)} />
            </label>
            <label>
              To
              <input type="date" value={dateTo} onChange={(e) => setDateTo(e.target.value)} />
            </label>
            <button type="button" className="btn" disabled={busy} onClick={() => void exportCsv()}>
              Export CSV
            </button>
          </div>
        </div>
        <div className="table-scroll">
          <table>
            <thead>
              <tr>
                <th>Recorded at</th>
                <th>Location</th>
                <th>Accuracy</th>
                <th>Source</th>
              </tr>
            </thead>
            <tbody>
              {history.length === 0 ? (
                <tr>
                  <td colSpan={4} className="muted">
                    No location history in this range.
                  </td>
                </tr>
              ) : (
                history.map((point) => (
                  <tr
                    key={point.event_id}
                    className={
                      selectedPoint?.event_id === point.event_id ? 'agent-row-selected' : undefined
                    }
                  >
                    <td>{formatDisplayDateTime(point.recorded_at)}</td>
                    <td>
                      <button
                        type="button"
                        className="linkish"
                        onClick={() => setSelectedPoint(point)}
                      >
                        {roundCoord(point.latitude)}, {roundCoord(point.longitude)}
                      </button>
                    </td>
                    <td>
                      {point.accuracy_meters != null
                        ? `${Math.round(point.accuracy_meters)} m`
                        : '—'}
                    </td>
                    <td>{point.source}</td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </section>

      <section className="panel" id="device-events">
        <div className="panel-toolbar">
          <h2>Recent device events</h2>
          <Link
            className="btn"
            to={`/agent-tracking/${device.server_device_id}?audit=1`}
            onClick={(e) => {
              e.preventDefault();
              setShowFullAudit(true);
              void loadEvents(100);
            }}
          >
            View full audit log
          </Link>
        </div>
        <p className="muted agent-help">
          {eventsTotal} meaningful event{eventsTotal === 1 ? '' : 's'}
          {!showFullAudit ? ' · showing latest 5' : ''}
        </p>
        {events.length === 0 ? (
          <p className="muted">No lifecycle events yet.</p>
        ) : (
          <ol className="agent-recent-events">
            {events.slice(0, showFullAudit ? events.length : 5).map((event) => (
              <li key={event.id}>
                <strong>{event.title || event.description}</strong>
                <span className="muted">
                  {formatDisplayDateTime(event.created_at)}
                  {event.actor_email ? ` · ${event.actor_email}` : ''}
                </span>
              </li>
            ))}
          </ol>
        )}
      </section>

      {confirm === 'disable' ? (
        <ConfirmDialog
          title="Disable device?"
          confirmLabel="Disable device"
          busy={busy}
          busyLabel="Disabling…"
          onCancel={() => setConfirm(null)}
          onConfirm={() => void runAction('disable', 'Device disabled')}
        >
          <p>
            The agent will be rejected while disabled. Heartbeat and location uploads stop until an
            administrator enables the device again.
          </p>
        </ConfirmDialog>
      ) : null}

      {confirm === 'deregister' ? (
        <ConfirmDialog
          title="Deregister device?"
          confirmLabel="Deregister device"
          busy={busy}
          busyLabel="Deregistering…"
          onCancel={() => setConfirm(null)}
          onConfirm={() => void runAction('deregister', 'Device deregistered')}
        >
          <p>
            Registration ends and the credential is invalidated. Location and audit history are
            retained.
          </p>
        </ConfirmDialog>
      ) : null}

      {confirm === 'delete' ? (
        <ConfirmDialog
          title="Delete agent device?"
          confirmLabel="Delete device"
          busy={busy}
          busyLabel="Deleting…"
          onCancel={() => setConfirm(null)}
          onConfirm={() => void deleteDevice()}
        >
          <p>
            Permanently delete <strong>{device.hostname}</strong> from the UI{' '}
            <strong>and the database</strong>. Location history and device events are removed and
            cannot be restored. The Windows Agent will need a new provisioning code to register
            again.
          </p>
        </ConfirmDialog>
      ) : null}
    </div>
  );
}
