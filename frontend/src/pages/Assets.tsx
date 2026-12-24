import { useEffect, useMemo, useRef, useState } from 'react';
import { Link, useLocation, useSearchParams } from 'react-router-dom';
import { api } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import { formatAssetTypeName, formatBrandModel, isOtherAssetType } from '../format';
import { IconEdit, IconTrash } from '../components/icons';
import AssetsTabs from '../components/AssetsTabs';
import ConfirmDialog from '../components/ConfirmDialog';
import FilterMenu from '../components/FilterMenu';
import PageHeader from '../components/PageHeader';
import SearchBar from '../components/SearchBar';
import StatusBadge from '../components/StatusBadge';
import TableRowLink from '../components/TableRowLink';
import { matchesSearch } from '../search';
import { useSilentRefresh } from '../refresh/useSilentRefresh';
import type { AssetListItem, AssetType } from '../types';
import { useNotice } from '../notice/NoticeContext';

const HEALTH_OPTIONS = [
  { value: '', label: 'All' },
  { value: 'HEALTHY', label: 'Healthy' },
  { value: 'ATTENTION', label: 'Attention' },
  { value: 'CRITICAL', label: 'Critical' },
  { value: 'OUT_OF_SERVICE', label: 'Out of service' },
];

// Stock-count assets are added without a serial number; this lists the ones still waiting for it.
const SERIAL_OPTIONS = [
  { value: '', label: 'All' },
  { value: 'missing', label: 'Serial not recorded' },
];

const LAPTOP_DESKTOP_FILTER = 'laptop-desktop';

function sortAssetTypes(types: AssetType[]) {
  const normal = types.filter((t) => !isOtherAssetType(t));
  const other = types.filter((t) => isOtherAssetType(t));
  normal.sort((a, b) => a.name.localeCompare(b.name));
  return [...normal, ...other];
}

function assetSequence(code: string) {
  const match = code.match(/(\d+)$/);
  return match ? Number(match[1]) : 0;
}

export default function Assets() {
  const { canWrite } = useAuth();
  const { notify } = useNotice();
  const canEdit = canWrite('assets');
  const serversSection = useLocation().pathname === '/assets/servers';
  const [params] = useSearchParams();
  const [items, setItems] = useState<AssetListItem[]>([]);
  const [types, setTypes] = useState<AssetType[]>([]);
  const [q, setQ] = useState('');
  const [status, setStatus] = useState(params.get('status') || '');
  const [health, setHealth] = useState(params.get('health') || '');
  const [serial, setSerial] = useState(params.get('serial') || '');
  const [assetTypeId, setAssetTypeId] = useState('');
  const [error, setError] = useState('');
  const [pendingDelete, setPendingDelete] = useState<AssetListItem | null>(null);
  const [deleteReason, setDeleteReason] = useState('');
  const [deleting, setDeleting] = useState(false);
  const [manageTypes, setManageTypes] = useState(false);
  const [typeError, setTypeError] = useState('');
  const [removingTypeId, setRemovingTypeId] = useState<number | null>(null);
  const [pendingTypeRemoval, setPendingTypeRemoval] = useState<AssetType | null>(null);
  const [savingLifeId, setSavingLifeId] = useState<number | null>(null);
  const [savingTrackId, setSavingTrackId] = useState<number | null>(null);
  const [lifeDrafts, setLifeDrafts] = useState<Record<number, string>>({});
  const [assignOpen, setAssignOpen] = useState(false);
  const [assignQuery, setAssignQuery] = useState('');
  const [assignChoices, setAssignChoices] = useState<AssetListItem[]>([]);
  const [assignSelected, setAssignSelected] = useState<number[]>([]);
  const [assignInUse, setAssignInUse] = useState(true);
  const [assigning, setAssigning] = useState(false);
  const [savingUseId, setSavingUseId] = useState<number | null>(null);
  const [pendingRemoval, setPendingRemoval] = useState<AssetListItem | null>(null);
  const [removing, setRemoving] = useState(false);
  const loadSeq = useRef(0);

  async function loadTypes() {
    const next = await api<AssetType[]>('/api/assets/types');
    setTypes(sortAssetTypes(next));
  }

  useEffect(() => {
    loadTypes().catch((e) => setError(e.message));
  }, []);

  useEffect(() => {
    setStatus(params.get('status') || '');
    setHealth(params.get('health') || '');
    setSerial(params.get('serial') || '');
  }, [params]);

  async function loadAssets() {
    const seq = ++loadSeq.current;
    const query = new URLSearchParams();
    if (status) query.set('status', status);
    if (health) query.set('health', health);
    if (serial === 'missing') query.set('no_serial', 'true');
    if (assetTypeId === LAPTOP_DESKTOP_FILTER) query.set('computers', 'true');
    else if (assetTypeId) query.set('asset_type_id', assetTypeId);
    if (serversSection) query.set('server_room', 'true');
    const next = await api<AssetListItem[]>(`/api/assets?${query}`);
    if (seq !== loadSeq.current) return;
    setItems(next);
  }

  useEffect(() => {
    setItems([]);
    void loadAssets().catch((e) => setError(e.message));
  }, [status, health, serial, assetTypeId, serversSection]);

  useSilentRefresh(() =>
    Promise.all([loadAssets(), loadTypes()])
      .then(() => setError(''))
      .catch(() => undefined),
  );

  async function confirmDelete() {
    if (!pendingDelete) return;
    setDeleting(true);
    setError('');
    try {
      await api(
        `/api/assets/${pendingDelete.id}?reason=${encodeURIComponent(deleteReason.trim())}`,
        { method: 'DELETE' },
      );
      setDeleteReason('');
      const removed = pendingDelete.asset_code;
      setPendingDelete(null);
      await loadAssets();
      notify(`Asset ${removed} deleted.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to delete asset');
      setPendingDelete(null);
    } finally {
      setDeleting(false);
    }
  }

  async function openAssign() {
    setError('');
    setAssignQuery('');
    setAssignSelected([]);
    setAssignInUse(true);
    try {
      const next = await api<AssetListItem[]>('/api/assets');
      setAssignChoices(
        next.filter((asset) => !asset.in_server_room && asset.status !== 'DUMPED' && asset.status !== 'LOST'),
      );
      setAssignOpen(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load assets');
    }
  }

  async function confirmAssign() {
    if (assignSelected.length === 0) return;
    setAssigning(true);
    setError('');
    try {
      await api('/api/assets/server-room', {
        method: 'POST',
        body: JSON.stringify({ asset_ids: assignSelected, assigned: true, in_use: assignInUse }),
      });
      setAssignOpen(false);
      await loadAssets();
      notify(
        assignSelected.length === 1
          ? 'Asset assigned to the server room.'
          : `${assignSelected.length} assets assigned to the server room.`,
        'Server room',
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to assign assets');
    } finally {
      setAssigning(false);
    }
  }

  async function saveServerRoomUse(asset: AssetListItem, inUse: boolean) {
    if (!asset.in_server_room || Boolean(asset.server_room_in_use) === inUse) return;
    setSavingUseId(asset.id);
    setError('');
    try {
      await api('/api/assets/server-room', {
        method: 'POST',
        body: JSON.stringify({ asset_ids: [asset.id], assigned: true, in_use: inUse }),
      });
      await loadAssets();
      notify(
        `${asset.asset_code} marked ${inUse ? 'In use' : 'Not in use'} in the server room.`,
        'Server room',
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to update server room use');
    } finally {
      setSavingUseId(null);
    }
  }

  async function confirmRemoval() {
    if (!pendingRemoval) return;
    setRemoving(true);
    setError('');
    try {
      await api('/api/assets/server-room', {
        method: 'POST',
        body: JSON.stringify({ asset_ids: [pendingRemoval.id], assigned: false }),
      });
      const code = pendingRemoval.asset_code;
      setPendingRemoval(null);
      await loadAssets();
      notify(`${code} returned from the server room.`, 'Server room');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to return asset from the server room');
      setPendingRemoval(null);
    } finally {
      setRemoving(false);
    }
  }

  const assignVisible = useMemo(
    () =>
      assignChoices.filter((asset) =>
        matchesSearch(assignQuery, [
          asset.asset_code,
          asset.asset_type_name,
          asset.asset_type_code,
          asset.brand,
          asset.model,
          asset.serial_number,
          asset.location,
        ]),
      ),
    [assignChoices, assignQuery],
  );

  const visible = useMemo(() => {
    const rows = items.filter((a) =>
      matchesSearch(q, [
        a.asset_code,
        a.asset_type_name,
        a.asset_type_code,
        a.brand,
        a.model,
        `${a.brand} ${a.model}`,
        a.serial_number,
        a.status,
        a.condition,
        a.current_employee_name,
        a.current_employee_code,
        a.location,
        a.server_room_in_use ? 'In use' : 'Not in use',
      ]),
    );
    if (assetTypeId !== LAPTOP_DESKTOP_FILTER) return rows;
    return [...rows].sort(
      (a, b) => assetSequence(a.asset_code) - assetSequence(b.asset_code) || a.asset_code.localeCompare(b.asset_code),
    );
  }, [items, q, assetTypeId]);

  const removableTypes = useMemo(
    () =>
      types
        .filter((t) => !isOtherAssetType(t))
        .sort((a, b) => (a.asset_count ?? 0) - (b.asset_count ?? 0) || a.name.localeCompare(b.name)),
    [types],
  );

  function storedLife(type: AssetType) {
    if (type.useful_life_years == null || type.useful_life_years === '') return '';
    const number = Number(type.useful_life_years);
    return Number.isFinite(number) ? String(number) : String(type.useful_life_years);
  }

  function draftLife(type: AssetType) {
    return lifeDrafts[type.id] ?? storedLife(type);
  }

  function lifeChanged(type: AssetType) {
    const draft = draftLife(type).trim();
    const stored = storedLife(type).trim();
    if (!draft && !stored) return false;
    const draftNumber = Number(draft);
    const storedNumber = Number(stored);
    if (draft !== '' && stored !== '' && Number.isFinite(draftNumber) && Number.isFinite(storedNumber)) {
      return draftNumber !== storedNumber;
    }
    return draft !== stored;
  }

  async function saveLife(type: AssetType) {
    const raw = draftLife(type).trim();
    if (raw !== '' && !(Number(raw) > 0)) {
      setTypeError('Useful life must be greater than 0');
      return;
    }
    setTypeError('');
    setSavingLifeId(type.id);
    try {
      await api(`/api/assets/types/${type.id}`, {
        method: 'PATCH',
        body: JSON.stringify({ useful_life_years: raw === '' ? null : raw }),
      });
      setLifeDrafts((current) => {
        const next = { ...current };
        delete next[type.id];
        return next;
      });
      await loadTypes();
      notify(
        raw === ''
          ? `Useful life cleared for ${formatAssetTypeName(type.name)}.`
          : `Useful life for ${formatAssetTypeName(type.name)} set to ${raw} years.`,
      );
    } catch (err) {
      setTypeError(err instanceof Error ? err.message : 'Failed to save useful life');
    } finally {
      setSavingLifeId(null);
    }
  }

  async function saveTracking(type: AssetType, track: boolean) {
    setTypeError('');
    setSavingTrackId(type.id);
    try {
      await api(`/api/assets/types/${type.id}`, {
        method: 'PATCH',
        body: JSON.stringify({ track_lifecycle: track }),
      });
      await Promise.all([loadTypes(), loadAssets()]);
    } catch (err) {
      setTypeError(err instanceof Error ? err.message : 'Failed to save lifecycle tracking');
    } finally {
      setSavingTrackId(null);
    }
  }

  async function removeType(type: AssetType) {
    setTypeError('');
    setRemovingTypeId(type.id);
    try {
      await api(`/api/assets/types/${type.id}`, { method: 'DELETE' });
      if (assetTypeId === String(type.id)) setAssetTypeId('');
      await loadTypes();
      notify(`${formatAssetTypeName(type.name)} removed from the type list.`);
    } catch (err) {
      setTypeError(err instanceof Error ? err.message : 'Failed to remove type');
    } finally {
      setRemovingTypeId(null);
      setPendingTypeRemoval(null);
    }
  }

  return (
    <div>
      <PageHeader
        title="Assets/Servers"
        subtitle={
          serversSection
            ? 'Assets kept in the server room'
            : 'Search and manage physical assets'
        }
        actions={
          canEdit ? (
            <>
              {serversSection ? (
                <button type="button" className="btn primary" onClick={() => void openAssign()}>
                  Assign to server room
                </button>
              ) : (
                <>
                  <button
                    type="button"
                    className="btn"
                    onClick={() => {
                      setTypeError('');
                      setManageTypes(true);
                    }}
                  >
                    Manage types
                  </button>
                  <Link className="btn primary" to="/assets/new">
                    Add asset
                  </Link>
                </>
              )}
            </>
          ) : undefined
        }
      />
      <AssetsTabs />
      {error ? <div className="alert error">{error}</div> : null}

      <SearchBar
        value={q}
        onChange={setQ}
        placeholder="Search asset ID, type, brand, model, status, condition, employee, location"
      >
        <FilterMenu
          label="Status"
          value={status}
          options={[
            { value: '', label: 'All' },
            ...['AVAILABLE', 'ASSIGNED', 'UNDER_REPAIR', 'DUMPED', 'LOST'].map((s) => ({
              value: s,
              label: s.replaceAll('_', ' '),
            })),
          ]}
          onChange={setStatus}
        />
        <FilterMenu label="Health" value={health} options={HEALTH_OPTIONS} onChange={setHealth} />
        <FilterMenu label="Serial" value={serial} options={SERIAL_OPTIONS} onChange={setSerial} />
        <FilterMenu
          label="Type"
          value={assetTypeId}
          options={[
            { value: '', label: 'All' },
            { value: LAPTOP_DESKTOP_FILTER, label: 'Laptop/Desktop' },
            ...types.map((t) => ({ value: String(t.id), label: formatAssetTypeName(t.name) })),
          ]}
          onChange={setAssetTypeId}
        />
      </SearchBar>

      <section className="panel">
        <div className="panel-toolbar">
          <p className="muted page-stats-count">
            Showing {visible.length} of {items.length}{' '}
            {serversSection ? 'server room asset' : 'asset'}
            {items.length === 1 ? '' : 's'}
          </p>
        </div>
        <div className="table-scroll">
          <table className={serversSection ? 'assets-table servers-table' : 'assets-table'}>
            <thead>
              <tr>
                <th>Asset</th>
                <th>Type</th>
                <th>Status</th>
                <th>Health</th>
                <th>Condition</th>
                <th>Warranty</th>
                {serversSection ? <th>Use</th> : <th>Assigned to</th>}
                <th>Location</th>
                {canEdit ? <th className="col-actions">Actions</th> : null}
              </tr>
            </thead>
            <tbody>
              {visible.length === 0 ? (
                <tr>
                  <td colSpan={serversSection ? (canEdit ? 9 : 8) : canEdit ? 9 : 8} className="muted">
                    {serversSection ? 'No server room assets found.' : 'No assets found.'}
                  </td>
                </tr>
              ) : (
                visible.map((a) => (
                  <TableRowLink key={a.id} to={`/assets/${a.id}`}>
                    <td>
                      <Link className="asset-primary" to={`/assets/${a.id}`}>
                        {a.asset_code}
                      </Link>
                      <div className="asset-secondary">{formatBrandModel(a.brand, a.model) || '—'}</div>
                      {serversSection ? (
                        <div className="asset-secondary">
                          {a.serial_number ? `Serial ${a.serial_number}` : 'Serial not recorded'}
                        </div>
                      ) : null}
                    </td>
                    <td>{formatAssetTypeName(a.asset_type_name)}</td>
                    <td>
                      <StatusBadge status={a.status} />
                    </td>
                    <td title={a.health_reason || undefined}>
                      {a.health_status ? <StatusBadge status={a.health_status} /> : <span className="muted">—</span>}
                    </td>
                    <td>
                      {a.condition ? <StatusBadge status={a.condition} /> : <span className="muted">—</span>}
                    </td>
                    <td>
                      {a.warranty_status && a.warranty_status !== 'NONE' ? (
                        <StatusBadge status={a.warranty_status} />
                      ) : (
                        <span className="muted">None</span>
                      )}
                    </td>
                    {serversSection ? (
                      <td>
                        {canEdit ? (
                          <select
                            className="server-room-use"
                            aria-label={`Use for ${a.asset_code}`}
                            value={a.server_room_in_use ? 'in_use' : 'not_in_use'}
                            disabled={savingUseId === a.id}
                            onClick={(e) => e.stopPropagation()}
                            onChange={(e) => void saveServerRoomUse(a, e.target.value === 'in_use')}
                          >
                            <option value="in_use">In use</option>
                            <option value="not_in_use">Not in use</option>
                          </select>
                        ) : (
                          <StatusBadge status={a.server_room_in_use ? 'IN_USE' : 'NOT_IN_USE'} />
                        )}
                      </td>
                    ) : (
                      <td>{a.current_employee_name || '—'}</td>
                    )}
                    <td>{a.location || '—'}</td>
                    {canEdit ? (
                      <td className="col-actions">
                        <div className="table-actions">
                          {a.status !== 'DUMPED' && a.status !== 'LOST' ? (
                            <Link
                              className="icon-btn edit"
                              to={`/assets/${a.id}/edit`}
                              title="Edit details"
                              aria-label={`Edit ${a.asset_code}`}
                            >
                              <IconEdit />
                            </Link>
                          ) : null}
                          {serversSection ? (
                            <button
                              type="button"
                              className="btn compact"
                              onClick={() => setPendingRemoval(a)}
                            >
                              Return
                            </button>
                          ) : (
                            <button
                              type="button"
                              className="icon-btn delete"
                              title={
                                a.can_delete === false
                                  ? 'This asset has been used or other records refer to it (an invoice, request or ticket), so its history is kept. Open it and use Dispose asset to retire it.'
                                  : 'Delete'
                              }
                              aria-label={`Delete ${a.asset_code}`}
                              // Only a definite "no" from the server greys this out; the server checks again on delete.
                              disabled={a.can_delete === false}
                              onClick={() => setPendingDelete(a)}
                            >
                              <IconTrash />
                            </button>
                          )}
                        </div>
                      </td>
                    ) : null}
                  </TableRowLink>
                ))
              )}
            </tbody>
          </table>
        </div>
      </section>

      {pendingDelete ? (
        <div className="modal-backdrop" onClick={() => !deleting && setPendingDelete(null)}>
          <div
            className="modal confirm-modal"
            role="dialog"
            aria-modal="true"
            aria-labelledby="asset-delete-title"
            onClick={(e) => e.stopPropagation()}
          >
            <p className="confirm-kicker">Asset Management</p>
            <h3 id="asset-delete-title">Delete asset</h3>
            <p>
              Delete <strong>{pendingDelete.asset_code}</strong>
              {formatBrandModel(pendingDelete.brand, pendingDelete.model)
                ? ` (${formatBrandModel(pendingDelete.brand, pendingDelete.model)})`
                : ''}
              ? This asset has never been assigned, repaired or retired, so it can be removed as a record
              added by mistake. This cannot be undone.
            </p>
            <label>
              Reason (required, kept in the audit trail)
              <textarea
                rows={2}
                value={deleteReason}
                onChange={(e) => setDeleteReason(e.target.value)}
                placeholder="For example: duplicate entry, wrong serial number"
              />
            </label>
            <div className="form-actions">
              <button type="button" className="btn" disabled={deleting} onClick={() => setPendingDelete(null)}>
                Cancel
              </button>
              <button
                type="button"
                className="btn danger"
                disabled={deleting || !deleteReason.trim()}
                onClick={() => void confirmDelete()}
              >
                {deleting ? 'Deleting…' : 'Delete'}
              </button>
            </div>
          </div>
        </div>
      ) : null}

      {manageTypes ? (
        <div className="modal-backdrop" onClick={() => setManageTypes(false)}>
          <div className="modal type-manage-modal" onClick={(e) => e.stopPropagation()}>
            <div className="type-manage-head">
              <h3>Asset types</h3>
              <p className="muted type-manage-hint">
                Useful life is in years. Leave it empty when that type has no standard life. Turn tracking off
                for consumables such as cables. A type can be removed only when no asset uses it.
              </p>
            </div>
            {typeError ? <div className="alert error">{typeError}</div> : null}
            <div className="type-manage-list">
              <table>
                <thead>
                  <tr>
                    <th>Type</th>
                    <th className="type-life">Useful life</th>
                    <th className="type-track">Tracking</th>
                    <th className="type-count">Assets</th>
                    <th className="type-actions"></th>
                  </tr>
                </thead>
                <tbody>
                  {removableTypes.length === 0 ? (
                    <tr>
                      <td colSpan={5} className="muted">
                        No types to manage.
                      </td>
                    </tr>
                  ) : (
                    removableTypes.map((t) => {
                      const inUse = (t.asset_count ?? 0) > 0;
                      return (
                        <tr key={t.id}>
                          <td className="type-name">{formatAssetTypeName(t.name)}</td>
                          <td className="type-life">
                            <label className="type-life-field">
                              <input
                                className="type-life-input"
                                type="number"
                                min="0.01"
                                step="0.01"
                                inputMode="decimal"
                                placeholder="—"
                                aria-label={`Useful life for ${formatAssetTypeName(t.name)}`}
                                value={draftLife(t)}
                                onChange={(e) =>
                                  setLifeDrafts((current) => ({ ...current, [t.id]: e.target.value }))
                                }
                              />
                              <span className="type-life-suffix">years</span>
                            </label>
                          </td>
                          <td className="type-track">
                            <input
                              type="checkbox"
                              aria-label={`Track lifecycle for ${formatAssetTypeName(t.name)}`}
                              checked={t.track_lifecycle !== false}
                              disabled={savingTrackId === t.id}
                              onChange={(e) => void saveTracking(t, e.target.checked)}
                            />
                          </td>
                          <td className="type-count">{t.asset_count ?? 0}</td>
                          <td className="type-actions">
                            {lifeChanged(t) ? (
                              <button
                                type="button"
                                className="btn compact"
                                disabled={savingLifeId === t.id}
                                onClick={() => void saveLife(t)}
                              >
                                {savingLifeId === t.id ? 'Saving…' : 'Save'}
                              </button>
                            ) : null}
                            {inUse ? (
                              <span className="type-in-use">In use</span>
                            ) : (
                              <button
                                type="button"
                                className="btn danger compact"
                                disabled={removingTypeId === t.id}
                                onClick={() => setPendingTypeRemoval(t)}
                              >
                                {removingTypeId === t.id ? 'Removing…' : 'Remove'}
                              </button>
                            )}
                          </td>
                        </tr>
                      );
                    })
                  )}
                </tbody>
              </table>
            </div>
            <div className="form-actions">
              <button type="button" className="btn" onClick={() => setManageTypes(false)}>
                Done
              </button>
            </div>
          </div>
        </div>
      ) : null}

      {assignOpen ? (
        <div className="modal-backdrop" onClick={() => !assigning && setAssignOpen(false)}>
          <div
            className="modal server-room-modal"
            role="dialog"
            aria-modal="true"
            aria-labelledby="server-room-assign-title"
            onClick={(e) => e.stopPropagation()}
          >
            <h3 id="server-room-assign-title">Assign to server room</h3>
            <p>Select the servers, switches, PoE switches, or other assets kept in the server room.</p>
            <fieldset className="server-room-use-choice">
              <legend>Use in the server room</legend>
              <label>
                <input
                  type="radio"
                  name="server-room-in-use"
                  checked={assignInUse}
                  onChange={() => setAssignInUse(true)}
                />
                In use
              </label>
              <label>
                <input
                  type="radio"
                  name="server-room-in-use"
                  checked={!assignInUse}
                  onChange={() => setAssignInUse(false)}
                />
                Not in use
              </label>
            </fieldset>
            <label>
              Search
              <input
                value={assignQuery}
                onChange={(e) => setAssignQuery(e.target.value)}
                placeholder="Search asset ID, type, brand, model, serial"
              />
            </label>
            <p className="muted server-room-selected">
              {assignSelected.length === 0
                ? `${assignVisible.length} asset${assignVisible.length === 1 ? '' : 's'} available`
                : `${assignSelected.length} selected`}
            </p>
            <div className="server-room-picker">
              {assignVisible.length === 0 ? (
                <p className="muted">No assets available to assign.</p>
              ) : (
                assignVisible.map((asset) => {
                  const checked = assignSelected.includes(asset.id);
                  return (
                    <label key={asset.id} className="server-room-choice">
                      <input
                        type="checkbox"
                        checked={checked}
                        aria-label={asset.asset_code}
                        onChange={() =>
                          setAssignSelected((current) =>
                            checked ? current.filter((id) => id !== asset.id) : [...current, asset.id],
                          )
                        }
                      />
                      <span className="server-room-choice-copy">
                        <strong>{asset.asset_code}</strong>
                        <span className="muted">
                          {formatAssetTypeName(asset.asset_type_name)}
                          {formatBrandModel(asset.brand, asset.model)
                            ? ` · ${formatBrandModel(asset.brand, asset.model)}`
                            : ''}
                        </span>
                        <span className="muted">
                          {asset.serial_number ? `Serial ${asset.serial_number}` : 'Serial not recorded'}
                          {asset.location ? ` · ${asset.location}` : ''}
                        </span>
                      </span>
                    </label>
                  );
                })
              )}
            </div>
            <div className="form-actions">
              <button type="button" className="btn" disabled={assigning} onClick={() => setAssignOpen(false)}>
                Cancel
              </button>
              <button
                type="button"
                className="btn primary"
                disabled={assigning || assignSelected.length === 0}
                onClick={() => void confirmAssign()}
              >
                {assigning ? 'Assigning…' : 'Assign'}
              </button>
            </div>
          </div>
        </div>
      ) : null}

      {pendingRemoval ? (
        <ConfirmDialog
          title="Return from server room"
          confirmLabel="Return"
          busyLabel="Returning…"
          busy={removing}
          tone="primary"
          onConfirm={() => void confirmRemoval()}
          onCancel={() => setPendingRemoval(null)}
        >
          <p>
            Return <strong>{pendingRemoval.asset_code}</strong>
            {formatBrandModel(pendingRemoval.brand, pendingRemoval.model)
              ? ` (${formatBrandModel(pendingRemoval.brand, pendingRemoval.model)})`
              : ''}{' '}
            from the server room? The asset stays in inventory and leaves this Servers list.
          </p>
        </ConfirmDialog>
      ) : null}

      {pendingTypeRemoval ? (
        <ConfirmDialog
          title="Remove asset type"
          confirmLabel="Remove type"
          busyLabel="Removing…"
          busy={removingTypeId === pendingTypeRemoval.id}
          onConfirm={() => void removeType(pendingTypeRemoval)}
          onCancel={() => setPendingTypeRemoval(null)}
        >
          <p>
            Remove <strong>{formatAssetTypeName(pendingTypeRemoval.name)}</strong> from the type list? No asset
            uses it, so nothing else changes. It stops appearing as a choice when adding assets; entering the same
            name as a custom type later brings it back.
          </p>
        </ConfirmDialog>
      ) : null}
    </div>
  );
}
