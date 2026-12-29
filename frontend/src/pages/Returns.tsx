import { useEffect, useMemo, useState, type FormEvent } from 'react';
import { api } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import { ASSET_CONDITIONS, assetSelectLabel, formatDisplayDate, todayIsoDate } from '../format';
import DateField from '../components/DateField';
import PageHeader from '../components/PageHeader';
import SearchBar from '../components/SearchBar';
import SearchableSelect from '../components/SearchableSelect';
import { matchesSearch } from '../search';
import { useSilentRefresh } from '../refresh/useSilentRefresh';
import type { AssetListItem, AssetReturn } from '../types';
import { ConditionCheckField, conditionPayload, type ConditionDraft } from '../components/ConditionCheck';
import ModuleLink from '../components/ModuleLink';
import { useNotice } from '../notice/NoticeContext';
import AccessoryFields from '../components/AccessoryFields';
import { accessoriesFromForm, accessoryResult } from '../accessories';

export default function Returns() {
  const { canRead, canWrite } = useAuth();
  const { notify } = useNotice();
  const canEdit = canWrite('returns');
  const [items, setItems] = useState<AssetReturn[]>([]);
  const [assigned, setAssigned] = useState<AssetListItem[]>([]);
  const [error, setError] = useState('');
  const [q, setQ] = useState('');
  const [showForm, setShowForm] = useState(false);
  const [assetId, setAssetId] = useState('');
  const [check, setCheck] = useState<ConditionDraft | null>(null);

  async function load() {
    const [returns, assets] = await Promise.all([
      api<AssetReturn[]>('/api/returns'),
      canRead('assets') || canWrite('returns')
        ? api<AssetListItem[]>('/api/assets?status=ASSIGNED')
        : Promise.resolve([] as AssetListItem[]),
    ]);
    setItems(returns);
    setAssigned(assets);
    setError('');
  }

  useEffect(() => {
    void load().catch((e) => setError(e.message));
  }, []);

  useSilentRefresh(() => load().catch(() => undefined));

  const visible = useMemo(
    () =>
      items.filter((r) =>
        matchesSearch(q, [r.asset_code, r.employee_name, r.return_date, r.condition, r.remarks]),
      ),
    [items, q],
  );

  const returning = assigned.find((a) => String(a.id) === assetId) ?? null;

  async function onSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const fd = new FormData(e.currentTarget);
    setError('');
    const issued = returning?.issued_accessories;
    const returned = accessoriesFromForm(fd, issued);
    const body: Record<string, unknown> = {
      asset_id: Number(fd.get('asset_id')),
      return_date: fd.get('return_date'),
      condition: fd.get('condition') || null,
      remarks: fd.get('remarks') || null,
      inspection_id: null as number | null,
    };
    if (returned) body.accessories = returned;
    try {
      Object.assign(body, await conditionPayload(check, { assetId: Number(fd.get('asset_id')), stage: 'RETURN' }));
      const saved = await api<AssetReturn>('/api/returns', {
        method: 'POST',
        body: JSON.stringify(body),
      });
      setShowForm(false);
      setAssetId('');
      setCheck(null);
      await load();
      notify(
        `${saved.asset_code} returned by ${saved.employee_name}. It is now available. ${accessoryResult(
          saved.missing_accessories,
          saved.unexpected_accessories,
        )}`.trim(),
        'Asset returned',
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed');
    }
  }

  const today = todayIsoDate();

  return (
    <div>
      <PageHeader
        title="Returns"
        subtitle="Employees returning assets to inventory"
        actions={
          canEdit ? (
            <button type="button" className="btn primary" onClick={() => setShowForm((v) => !v)}>
              {showForm ? 'Cancel' : 'Return asset'}
            </button>
          ) : undefined
        }
      />
      {error ? <div className="alert error">{error}</div> : null}

      {showForm && canEdit ? (
        <form className="panel form-grid" onSubmit={onSubmit}>
          <label>
            Assigned asset
            <SearchableSelect
              required
              name="asset_id"
              value={assetId}
              placeholder="Select…"
              options={assigned.map((a) => ({
                value: String(a.id),
                label: `${assetSelectLabel(a)} — ${a.current_employee_name}`,
              }))}
              onChange={(value) => {
                setAssetId(value);
                setCheck(null);
              }}
            />
          </label>
          <label>
            Return date
            <DateField name="return_date" defaultValue={today} required />
          </label>
          <label>
            Condition
            <select name="condition" defaultValue="">
              <option value="">
                Keep current
                {returning ? ` (${returning.condition})` : ''}
              </option>
              {ASSET_CONDITIONS.map((value) => (
                <option key={value}>{value}</option>
              ))}
            </select>
          </label>
          <AccessoryFields
            key={assetId || 'none'}
            issued={returning ? (returning.issued_accessories ?? null) : undefined}
          />
          <label className="full">
            Remarks
            <textarea name="remarks" rows={2} />
          </label>
          <ConditionCheckField
            assetId={assetId ? Number(assetId) : null}
            stage="RETURN"
            value={check}
            onChange={setCheck}
          />
          <div className="form-actions full">
            <button className="btn primary" type="submit">
              Confirm return
            </button>
          </div>
        </form>
      ) : null}

      <SearchBar
        value={q}
        onChange={setQ}
        placeholder="Search asset, employee, return date, condition, remarks"
      />

      <section className="panel">
        <div className="panel-toolbar">
          <p className="muted page-stats-count">
            Showing {visible.length} of {items.length} return{items.length === 1 ? '' : 's'}
          </p>
        </div>
        <div className="table-scroll">
        <table className="returns-table">
          <thead>
            <tr>
              <th>Asset</th>
              <th>Employee</th>
              <th>Return date</th>
              <th>Condition</th>
              <th>Remarks</th>
            </tr>
          </thead>
          <tbody>
            {visible.length === 0 ? (
              <tr>
                <td colSpan={5} className="muted">
                  No returns found.
                </td>
              </tr>
            ) : (
              visible.map((r) => (
                <tr key={r.id}>
                  <td>
                    <ModuleLink module="assets" to={`/assets/${r.asset_id}`}>{r.asset_code}</ModuleLink>
                  </td>
                  <td>{r.employee_name}</td>
                  <td>{formatDisplayDate(r.return_date)}</td>
                  <td>{r.condition || '—'}</td>
                  <td>{r.remarks || '—'}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
        </div>
      </section>
    </div>
  );
}
