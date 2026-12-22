import { useEffect, useMemo, useState, type FormEvent } from 'react';
import { api } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import { assetSelectLabel, formatDisplayDate, todayIsoDate } from '../format';
import DateField from '../components/DateField';
import { IconEdit } from '../components/icons';
import PageHeader from '../components/PageHeader';
import SearchBar from '../components/SearchBar';
import SearchableSelect from '../components/SearchableSelect';
import StatusBadge from '../components/StatusBadge';
import { matchesSearch } from '../search';
import { useSilentRefresh } from '../refresh/useSilentRefresh';
import type { AssetListItem, Repair, Vendor } from '../types';
import { ConditionCheckField, conditionPayload, type ConditionDraft } from '../components/ConditionCheck';
import { EmailHistory, EmailVendorDialog } from '../components/VendorEmail';
import type { OutboxEmail } from '../types';
import ModuleLink from '../components/ModuleLink';
import { useNotice } from '../notice/NoticeContext';
import AccessoryFields from '../components/AccessoryFields';
import { accessoriesFromForm } from '../accessories';

export default function Repairs() {
  const { canRead, canWrite } = useAuth();
  const { notify } = useNotice();
  const canEdit = canWrite('repairs');
  const [items, setItems] = useState<Repair[]>([]);
  const [assets, setAssets] = useState<AssetListItem[]>([]);
  const [vendors, setVendors] = useState<Vendor[]>([]);
  const [error, setError] = useState('');
  const [q, setQ] = useState('');
  const [showForm, setShowForm] = useState(false);
  const [completeId, setCompleteId] = useState<number | null>(null);
  const [cancelId, setCancelId] = useState<number | null>(null);
  const [modalError, setModalError] = useState('');
  const [editRepair, setEditRepair] = useState<Repair | null>(null);
  const [assetId, setAssetId] = useState('');
  const [repairVendor, setRepairVendor] = useState('');
  const [editVendor, setEditVendor] = useState('');
  // Condition checks for sending to repair and for receiving back.
  const [dispatchCheck, setDispatchCheck] = useState<ConditionDraft | null>(null);
  const [receivedCheck, setReceivedCheck] = useState<ConditionDraft | null>(null);
  // Vendor email (plan item 3): which repair is being emailed, and whose history is open.
  const [emailRepairId, setEmailRepairId] = useState<number | null>(null);
  const [historyRepair, setHistoryRepair] = useState<Repair | null>(null);
  const [history, setHistory] = useState<OutboxEmail[] | null>(null);

  async function openHistory(repair: Repair) {
    setHistoryRepair(repair);
    setHistory(null);
    try {
      setHistory(await api<OutboxEmail[]>(`/api/repairs/${repair.id}/emails`));
    } catch (err) {
      setHistory([]);
      setError(err instanceof Error ? err.message : 'Could not load emails');
    }
  }

  async function load() {
    const [repairs, allAssets, allVendors] = await Promise.all([
      api<Repair[]>('/api/repairs'),
      canRead('assets') || canWrite('repairs')
        ? api<AssetListItem[]>('/api/assets')
        : Promise.resolve([] as AssetListItem[]),
      canRead('vendors') || canWrite('repairs')
        ? api<Vendor[]>('/api/vendors')
        : Promise.resolve([] as Vendor[]),
    ]);
    setItems(repairs);
    setAssets(allAssets.filter((a) => !['DUMPED', 'UNDER_REPAIR'].includes(a.status)));
    setVendors(allVendors);
    setError('');
  }

  useEffect(() => {
    void load().catch((e) => setError(e.message));
  }, []);

  useSilentRefresh(() => load().catch(() => undefined));

  const visible = useMemo(
    () =>
      items.filter((r) =>
        matchesSearch(q, [
          r.asset_code,
          r.brand,
          r.model,
          r.problem,
          r.repair_date,
          r.repair_vendor,
          r.repair_cost,
          r.repair_cost != null ? `₹${r.repair_cost}` : '',
          r.status,
        ]),
      ),
    [items, q],
  );

  async function onCreate(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const fd = new FormData(e.currentTarget);
    setError('');
    try {
      const evidence = await conditionPayload(dispatchCheck, { assetId: Number(fd.get('asset_id')), stage: 'REPAIR_DISPATCH' });
      const created = await api<Repair>('/api/repairs', {
        method: 'POST',
        body: JSON.stringify({
          asset_id: Number(fd.get('asset_id')),
          repair_date: fd.get('repair_date'),
          problem: fd.get('problem'),
          repair_vendor: fd.get('repair_vendor') || null,
          repair_cost: fd.get('repair_cost') ? Number(fd.get('repair_cost')) : null,
          remarks: fd.get('remarks') || null,
          ...evidence,
        }),
      });
      setShowForm(false);
      setAssetId('');
      setDispatchCheck(null);
      setRepairVendor('');
      await load();
      notify(`${created.asset_code} sent for repair.`, 'Sent for repair');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed');
    }
  }

  function openEdit(repair: Repair) {
    setModalError('');
    setEditRepair(repair);
    setEditVendor(repair.repair_vendor || '');
  }

  async function onEdit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (editRepair == null) return;
    const fd = new FormData(e.currentTarget);
    setModalError('');
    try {
      await api(`/api/repairs/${editRepair.id}`, {
        method: 'PUT',
        body: JSON.stringify({
          repair_date: fd.get('repair_date'),
          problem: fd.get('problem'),
          repair_vendor: fd.get('repair_vendor') || null,
          repair_cost: fd.get('repair_cost') ? Number(fd.get('repair_cost')) : null,
          remarks: fd.get('remarks') || null,
        }),
      });
      setEditRepair(null);
      await load();
      notify(`Repair details for ${editRepair.asset_code} saved.`, 'Repair updated');
    } catch (err) {
      setModalError(err instanceof Error ? err.message : 'Failed');
    }
  }

  const completing = items.find((r) => r.id === completeId) ?? null;
  const cancelling = items.find((r) => r.id === cancelId) ?? null;

  // A repair sent while the asset was assigned can hand it back to that holder.
  function hadHolder(repair: Repair) {
    return repair.previous_status !== 'AVAILABLE';
  }

  function restoreChoice(fd: FormData, repair: Repair) {
    return hadHolder(repair) ? fd.get('restore_to_employee') === 'on' : null;
  }

  function whereItWent(restore: boolean | null) {
    return restore === false || restore === null ? 'It is now available.' : 'It is back with its holder.';
  }

  function openComplete(id: number) {
    setModalError('');
    setCancelId(null);
    setCompleteId(id);
  }

  function openCancel(id: number) {
    setModalError('');
    setCompleteId(null);
    setCancelId(id);
  }

  function closeModals() {
    setReceivedCheck(null);
    setCompleteId(null);
    setCancelId(null);
    setModalError('');
  }

  async function onComplete(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (completing == null) return;
    const fd = new FormData(e.currentTarget);
    setModalError('');
    try {
      const evidence = await conditionPayload(receivedCheck, { assetId: completing.asset_id, stage: 'REPAIR_RECEIVED' });
      await api(`/api/repairs/${completing.id}/complete`, {
        method: 'POST',
        body: JSON.stringify({
          returned_date: fd.get('returned_date'),
          repair_cost: fd.get('repair_cost') ? Number(fd.get('repair_cost')) : null,
          restore_to_employee: restoreChoice(fd, completing),
          remarks: fd.get('remarks') || null,
          ...evidence,
          ...(restoreChoice(fd, completing) === false
            ? {
                accessories: accessoriesFromForm(fd, completing.issued_accessories ?? null),
              }
            : {}),
        }),
      });
      closeModals();
      await load();
      notify(
        `Repair for ${completing.asset_code} completed. ${whereItWent(restoreChoice(fd, completing))}`,
        'Repair completed',
      );
    } catch (err) {
      setModalError(err instanceof Error ? err.message : 'Failed');
    }
  }

  async function onCancelRepair(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (cancelling == null) return;
    const fd = new FormData(e.currentTarget);
    setModalError('');
    try {
      await api(`/api/repairs/${cancelling.id}/cancel`, {
        method: 'POST',
        body: JSON.stringify({
          cancel_date: fd.get('cancel_date'),
          reason: fd.get('reason'),
          restore_to_employee: restoreChoice(fd, cancelling),
          ...(restoreChoice(fd, cancelling) === false
            ? {
                accessories: accessoriesFromForm(fd, cancelling.issued_accessories ?? null),
              }
            : {}),
        }),
      });
      closeModals();
      await load();
      notify(
        `Repair for ${cancelling.asset_code} cancelled. ${whereItWent(restoreChoice(fd, cancelling))}`,
        'Repair cancelled',
      );
    } catch (err) {
      setModalError(err instanceof Error ? err.message : 'Failed');
    }
  }

  const today = todayIsoDate();

  return (
    <div>
      <PageHeader
        title="Repairs"
        subtitle="Track assets sent for repair"
        actions={
          canEdit ? (
            <button type="button" className="btn primary" onClick={() => setShowForm((v) => !v)}>
              {showForm ? 'Cancel' : 'Send for repair'}
            </button>
          ) : undefined
        }
      />
      {error ? <div className="alert error">{error}</div> : null}

      {showForm && canEdit ? (
        <form className="panel form-grid" onSubmit={onCreate}>
          <label>
            Asset
            <SearchableSelect
              required
              name="asset_id"
              value={assetId}
              placeholder="Select…"
              options={assets.map((a) => ({ value: String(a.id), label: assetSelectLabel(a) }))}
              onChange={(value) => {
                setAssetId(value);
                setDispatchCheck(null);
              }}
            />
          </label>
          <label>
            Repair date
            <DateField name="repair_date" defaultValue={today} required />
          </label>
          <label className="full">
            Problem
            <textarea name="problem" rows={3} required />
          </label>
          <label>
            Repair vendor
            <SearchableSelect
              name="repair_vendor"
              value={repairVendor}
              placeholder="Select vendor…"
              options={vendors.map((v) => ({ value: v.name, label: v.name }))}
              onChange={setRepairVendor}
            />
          </label>
          <label>
            Cost
            <input name="repair_cost" type="number" step="0.01" min="0" />
          </label>
          <ConditionCheckField
            assetId={assetId ? Number(assetId) : null}
            stage="REPAIR_DISPATCH"
            value={dispatchCheck}
            onChange={setDispatchCheck}
          />
          <div className="form-actions full">
            <button className="btn primary" type="submit">
              Create repair
            </button>
          </div>
        </form>
      ) : null}

      <SearchBar
        value={q}
        onChange={setQ}
        placeholder="Search asset, problem, sent, vendor, cost, status"
      />

      <section className="panel">
        <div className="table-scroll">
        <table className="repairs-table">
          <thead>
            <tr>
              <th>Asset</th>
              <th>Problem</th>
              <th>Sent</th>
              <th>Vendor</th>
              <th>Cost</th>
              <th>Status</th>
              <th className="col-actions">Actions</th>
            </tr>
          </thead>
          <tbody>
            {visible.length === 0 ? (
              <tr>
                <td colSpan={7} className="muted">
                  No repairs found.
                </td>
              </tr>
            ) : (
              visible.map((r) => (
                <tr key={r.id}>
                  <td>
                    <ModuleLink module="assets" to={`/assets/${r.asset_id}`}>{r.asset_code}</ModuleLink>
                  </td>
                  <td>{r.problem}</td>
                  <td>{formatDisplayDate(r.repair_date)}</td>
                  <td>{r.repair_vendor || '—'}</td>
                  <td>{r.repair_cost != null ? `₹${r.repair_cost}` : '—'}</td>
                  <td>
                    <StatusBadge status={r.status} />
                  </td>
                  <td className="col-actions">
                    <div className="table-actions">
                      {canEdit ? (
                        <button
                          type="button"
                          className="icon-btn edit"
                          title="Edit details"
                          aria-label={`Edit repair for ${r.asset_code}`}
                          onClick={() => openEdit(r)}
                        >
                          <IconEdit />
                        </button>
                      ) : null}
                      {canEdit && r.status === 'In Progress' ? (
                        <button type="button" className="btn" onClick={() => setEmailRepairId(r.id)}>
                          Email vendor
                        </button>
                      ) : null}
                      <button type="button" className="btn" onClick={() => void openHistory(r)}>
                        Emails
                      </button>
                      {canEdit && r.status === 'In Progress' ? (
                        <>
                          <button type="button" className="btn" onClick={() => openComplete(r.id)}>
                            Complete
                          </button>
                          <button type="button" className="btn" onClick={() => openCancel(r.id)}>
                            Cancel
                          </button>
                        </>
                      ) : (
                        formatDisplayDate(r.returned_date)
                      )}
                    </div>
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
        </div>
      </section>

      {emailRepairId != null ? (
        <EmailVendorDialog
          repairId={emailRepairId}
          vendors={vendors}
          onClose={() => setEmailRepairId(null)}
          onSent={() => setEmailRepairId(null)}
        />
      ) : null}
      {historyRepair != null ? (
        <div className="modal-backdrop" onClick={() => setHistoryRepair(null)}>
          <div className="modal email-modal" role="dialog" aria-modal="true" aria-label="Repair emails" onClick={(e) => e.stopPropagation()}>
            <h3>Emails · {historyRepair.asset_code}</h3>
            {history === null ? (
              <p className="muted">Loading…</p>
            ) : (
              <EmailHistory emails={history} canAct={canEdit} onChanged={() => void openHistory(historyRepair)} />
            )}
            <div className="form-actions">
              <button type="button" className="btn" onClick={() => setHistoryRepair(null)} autoFocus>
                Close
              </button>
            </div>
          </div>
        </div>
      ) : null}
      {editRepair != null ? (
        <div className="modal-backdrop" onClick={() => setEditRepair(null)}>
          <div className="modal" onClick={(e) => e.stopPropagation()}>
            <form onSubmit={onEdit}>
              <h3>Edit repair — {editRepair.asset_code}</h3>
              {modalError ? <div className="alert error">{modalError}</div> : null}
              <label>
                Repair date
                <DateField name="repair_date" defaultValue={editRepair.repair_date} required />
              </label>
              <label>
                Problem
                <textarea name="problem" rows={3} defaultValue={editRepair.problem} required />
              </label>
              <label>
                Repair vendor
                <SearchableSelect
                  name="repair_vendor"
                  value={editVendor}
                  placeholder="Select vendor…"
                  options={vendors.map((v) => ({ value: v.name, label: v.name }))}
                  onChange={setEditVendor}
                />
              </label>
              <label>
                Cost
                <input
                  name="repair_cost"
                  type="number"
                  step="0.01"
                  min="0"
                  defaultValue={editRepair.repair_cost ?? ''}
                />
              </label>
              <label>
                Remarks
                <textarea name="remarks" rows={2} defaultValue={editRepair.remarks || ''} />
              </label>
              <div className="form-actions">
                <button type="button" className="btn" onClick={() => setEditRepair(null)}>
                  Cancel
                </button>
                <button className="btn primary">Save changes</button>
              </div>
            </form>
          </div>
        </div>
      ) : null}

      {completing != null ? (
        <div className="modal-backdrop" onClick={closeModals}>
          <div className="modal" onClick={(e) => e.stopPropagation()}>
            <form onSubmit={onComplete}>
              <h3>Complete repair — {completing.asset_code}</h3>
              {modalError ? <div className="alert error">{modalError}</div> : null}
              <label>
                Returned date
                <DateField name="returned_date" defaultValue={today} required />
              </label>
              <label>
                Final cost
                <input
                  name="repair_cost"
                  type="number"
                  step="0.01"
                  min="0"
                  defaultValue={completing.repair_cost ?? ''}
                />
              </label>
              {hadHolder(completing) ? (
                <label className="checkbox">
                  <input name="restore_to_employee" type="checkbox" defaultChecked /> Give it back to
                  the person or team who had it
                </label>
              ) : null}
              {completing.issued_accessories != null ? (
                <AccessoryFields key={`complete-${completing.id}`} issued={completing.issued_accessories} />
              ) : null}
              <label>
                Remarks
                <textarea name="remarks" rows={2} />
              </label>
              <ConditionCheckField
                assetId={completing.asset_id}
                stage="REPAIR_RECEIVED"
                value={receivedCheck}
                onChange={setReceivedCheck}
              />
              <div className="form-actions">
                <button type="button" className="btn" onClick={closeModals}>
                  Close
                </button>
                <button className="btn primary">Mark completed</button>
              </div>
            </form>
          </div>
        </div>
      ) : null}

      {cancelling != null ? (
        <div className="modal-backdrop" onClick={closeModals}>
          <div className="modal" onClick={(e) => e.stopPropagation()}>
            <form onSubmit={onCancelRepair}>
              <h3>Cancel repair — {cancelling.asset_code}</h3>
              <p className="muted">
                The repair is closed without counting as a repair. Its cost is not added to the
                asset&apos;s repair total.
              </p>
              {modalError ? <div className="alert error">{modalError}</div> : null}
              <label>
                Cancel date
                <DateField name="cancel_date" defaultValue={today} required />
              </label>
              <label>
                Reason
                <textarea name="reason" rows={2} required />
              </label>
              {hadHolder(cancelling) ? (
                <label className="checkbox">
                  <input name="restore_to_employee" type="checkbox" defaultChecked /> Give it back to
                  the person or team who had it
                </label>
              ) : null}
              {cancelling.issued_accessories != null ? (
                <AccessoryFields key={`cancel-${cancelling.id}`} issued={cancelling.issued_accessories} />
              ) : null}
              <div className="form-actions">
                <button type="button" className="btn" onClick={closeModals}>
                  Close
                </button>
                <button className="btn danger">Cancel repair</button>
              </div>
            </form>
          </div>
        </div>
      ) : null}
    </div>
  );
}
