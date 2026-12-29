import { useEffect, useMemo, useState, type FormEvent } from 'react';
import { Link } from 'react-router-dom';
import { api } from '../api/client';
import AgentMap from '../components/AgentMap';
import ConfirmDialog from '../components/ConfirmDialog';
import PageHeader from '../components/PageHeader';
import SearchBar from '../components/SearchBar';
import StatusBadge from '../components/StatusBadge';
import TableRowLink from '../components/TableRowLink';
import { formatBrandModel, formatDisplayDateTime } from '../format';
import { matchesSearch } from '../search';
import { useSilentRefresh } from '../refresh/useSilentRefresh';
import { useNotice } from '../notice/NoticeContext';
import type { AgentDevice, AgentProvisioningCode, AssetListItem } from '../types';

function locationLabel(device: AgentDevice) {
  if (device.last_latitude == null || device.last_longitude == null) {
    return 'No location received';
  }
  const coords = `${device.last_latitude.toFixed(5)}, ${device.last_longitude.toFixed(5)}`;
  return device.location_is_stale ? `${coords} (stale)` : coords;
}

function permissionLabel(status: string | null) {
  if (!status) return 'Unknown';
  const map: Record<string, string> = {
    allowed: 'Allowed',
    granted: 'Allowed',
    denied: 'Denied',
    notAuthorised: 'Not authorised',
    disabled: 'Disabled',
    unavailable: 'Unavailable',
    unknown: 'Unknown',
  };
  return map[status] || status;
}

export default function AgentTracking() {
  const { notify } = useNotice();
  const [items, setItems] = useState<AgentDevice[]>([]);
  const [assets, setAssets] = useState<AssetListItem[]>([]);
  const [q, setQ] = useState('');
  const [employeeFilter, setEmployeeFilter] = useState('');
  const [assetFilter, setAssetFilter] = useState('');
  const [deviceFilter, setDeviceFilter] = useState('');
  const [error, setError] = useState('');
  const [showIssue, setShowIssue] = useState(false);
  const [issueAssetId, setIssueAssetId] = useState('');
  const [issuedCode, setIssuedCode] = useState<AgentProvisioningCode | null>(null);
  const [issuing, setIssuing] = useState(false);
  const [pendingDelete, setPendingDelete] = useState<AgentDevice | null>(null);
  const [deleting, setDeleting] = useState(false);

  async function load() {
    const [devices, assetRows] = await Promise.all([
      api<AgentDevice[]>('/api/agent/devices'),
      api<AssetListItem[]>('/api/assets'),
    ]);
    setItems(devices);
    setAssets(assetRows);
    setError('');
  }

  useEffect(() => {
    void load().catch((e) => setError(e.message));
  }, []);

  useSilentRefresh(() => load().catch(() => undefined));

  const employees = useMemo(() => {
    const names = new Map<number, string>();
    for (const d of items) {
      if (d.employee_id != null && d.employee_name) names.set(d.employee_id, d.employee_name);
    }
    return [...names.entries()].sort((a, b) => a[1].localeCompare(b[1]));
  }, [items]);

  const visible = useMemo(() => {
    return items.filter((device) => {
      if (employeeFilter && String(device.employee_id) !== employeeFilter) return false;
      if (assetFilter && String(device.asset_id) !== assetFilter) return false;
      if (deviceFilter && device.server_device_id !== deviceFilter) return false;
      return matchesSearch(q, [
        device.hostname,
        device.asset_code,
        device.employee_name,
        device.registration_status,
        device.agent_version,
        device.location_status,
        device.presence,
        device.server_device_id,
      ]);
    });
  }, [items, q, employeeFilter, assetFilter, deviceFilter]);

  async function onIssue(e: FormEvent) {
    e.preventDefault();
    if (!issueAssetId) return;
    setIssuing(true);
    setError('');
    try {
      const created = await api<AgentProvisioningCode>('/api/agent/provisioning-codes', {
        method: 'POST',
        body: JSON.stringify({ asset_id: Number(issueAssetId), expires_in_hours: 48 }),
      });
      setIssuedCode(created);
      notify(`Provisioning code issued for asset ${created.asset_code || issueAssetId}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not issue code');
    } finally {
      setIssuing(false);
    }
  }

  async function confirmDelete() {
    if (!pendingDelete) return;
    setDeleting(true);
    setError('');
    try {
      await api(`/api/agent/devices/${pendingDelete.server_device_id}`, { method: 'DELETE' });
      notify(`Deleted agent device ${pendingDelete.hostname}`);
      setPendingDelete(null);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not delete device');
      setPendingDelete(null);
    } finally {
      setDeleting(false);
    }
  }

  return (
    <div>
      <PageHeader
        title="Agent Tracking"
        subtitle="Registered Windows agents, heartbeats, and consent-based location."
        actions={
          <button type="button" className="btn primary" onClick={() => setShowIssue((v) => !v)}>
            {showIssue ? 'Close' : 'Issue provisioning code'}
          </button>
        }
      />

      {error ? <div className="alert error">{error}</div> : null}

      {showIssue ? (
        <section className="panel">
          <h2>Issue provisioning code</h2>
          <p className="muted">
            Codes are single-use, hashed at rest, and shown once. Bind the code to the asset the laptop
            belongs to.
          </p>
          <form className="form-grid" onSubmit={onIssue}>
            <label>
              Asset
              <select
                value={issueAssetId}
                onChange={(e) => setIssueAssetId(e.target.value)}
                required
              >
                <option value="">Select asset…</option>
                {assets.map((asset) => (
                  <option key={asset.id} value={asset.id}>
                    {asset.asset_code} · {asset.brand} {asset.model}
                  </option>
                ))}
              </select>
            </label>
            <div className="form-actions">
              <button type="submit" className="btn primary" disabled={issuing}>
                {issuing ? 'Issuing…' : 'Generate code'}
              </button>
            </div>
          </form>
          {issuedCode?.code ? (
            <div className="agent-code-reveal">
              <strong>Show this code once to IT / the employee:</strong>
              <code>{issuedCode.code}</code>
              <span className="muted">
                Expires {formatDisplayDateTime(issuedCode.expires_at)}. It will not be shown again.
              </span>
            </div>
          ) : null}
        </section>
      ) : null}

      {visible.some((d) => d.last_latitude == null) ? (
        <div className="alert warning">
          Registered devices appear below. The map stays empty until the Windows Agent uploads a
          real location (Privacy consent + Windows location allowed). If the agent shows “refused by
          AMS”, restart the agent after this fix so it collects and sends a fresh location.
        </div>
      ) : null}

      <section className="panel">
        <div className="panel-toolbar agent-filters">
          <h2>Registered devices</h2>
          <SearchBar value={q} onChange={setQ} placeholder="Search hostname, asset, employee…" />
          <select value={employeeFilter} onChange={(e) => setEmployeeFilter(e.target.value)}>
            <option value="">All employees</option>
            {employees.map(([id, name]) => (
              <option key={id} value={id}>
                {name}
              </option>
            ))}
          </select>
          <select value={assetFilter} onChange={(e) => setAssetFilter(e.target.value)}>
            <option value="">All assets</option>
            {items
              .filter((d) => d.asset_id != null)
              .map((d) => (
                <option key={d.server_device_id} value={d.asset_id ?? ''}>
                  {d.asset_code}
                </option>
              ))}
          </select>
          <select value={deviceFilter} onChange={(e) => setDeviceFilter(e.target.value)}>
            <option value="">All devices</option>
            {items.map((d) => (
              <option key={d.server_device_id} value={d.server_device_id}>
                {d.hostname}
              </option>
            ))}
          </select>
        </div>

        <div className="table-scroll">
          <table className="agent-table">
            <thead>
              <tr>
                <th>Asset ID</th>
                <th>Hostname</th>
                <th>Assigned employee</th>
                <th>Registration</th>
                <th>Agent version</th>
                <th>Last heartbeat</th>
                <th>Last known location</th>
                <th>Location permission</th>
                <th>Presence</th>
                <th className="col-actions">Actions</th>
              </tr>
            </thead>
            <tbody>
              {visible.length === 0 ? (
                <tr>
                  <td colSpan={10} className="muted">
                    No registered agent devices yet.
                  </td>
                </tr>
              ) : (
                visible.map((device) => (
                  <TableRowLink key={device.server_device_id} to={`/agent-tracking/${device.server_device_id}`}>
                    <td>
                      {device.asset_code ? (
                        <Link to={`/assets/${device.asset_id}`}>{device.asset_code}</Link>
                      ) : (
                        '—'
                      )}
                    </td>
                    <td>{device.hostname}</td>
                    <td>{device.employee_name || '—'}</td>
                    <td>
                      <StatusBadge status={device.registration_status} />
                    </td>
                    <td>{device.agent_version || '—'}</td>
                    <td>{formatDisplayDateTime(device.last_heartbeat_at)}</td>
                    <td>{locationLabel(device)}</td>
                    <td>{permissionLabel(device.location_status)}</td>
                    <td>
                      <StatusBadge status={device.presence} />
                    </td>
                    <td className="col-actions">
                      <button
                        type="button"
                        className="btn action-btn danger-soft"
                        title={`Delete ${device.hostname}`}
                        aria-label={`Delete ${device.hostname}`}
                        disabled={deleting}
                        onClick={() => setPendingDelete(device)}
                      >
                        Delete
                      </button>
                    </td>
                  </TableRowLink>
                ))
              )}
            </tbody>
          </table>
        </div>
      </section>

      <section className="panel">
        <div className="panel-toolbar">
          <h2>Fleet map</h2>
        </div>
        <AgentMap mode="fleet" devices={visible} />
      </section>

      {pendingDelete ? (
        <ConfirmDialog
          title="Delete agent device?"
          confirmLabel="Delete device"
          busyLabel="Deleting…"
          busy={deleting}
          tone="danger"
          onConfirm={() => void confirmDelete()}
          onCancel={() => !deleting && setPendingDelete(null)}
        >
          <p>
            Permanently delete <strong>{pendingDelete.hostname}</strong>
            {pendingDelete.asset_code ? (
              <>
                {' '}
                ({pendingDelete.asset_code})
              </>
            ) : null}{' '}
            from the UI <strong>and the database</strong>. Location history and device events for
            this agent are removed and cannot be restored. The Windows Agent will need a new
            provisioning code to register again.
          </p>
        </ConfirmDialog>
      ) : null}
    </div>
  );
}
