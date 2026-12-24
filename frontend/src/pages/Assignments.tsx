import { useEffect, useMemo, useState, type FormEvent } from 'react';
import { useSearchParams } from 'react-router-dom';
import { api } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import { ASSET_CONDITIONS, assetSelectLabel, formatAssetTypeName, formatBrandModel, formatDisplayDate, todayIsoDate } from '../format';
import AssignmentTarget, { type AssignmentKind } from '../components/AssignmentTarget';
import DateField from '../components/DateField';
import PageHeader from '../components/PageHeader';
import SearchBar from '../components/SearchBar';
import SearchableSelect from '../components/SearchableSelect';
import TableRowLink from '../components/TableRowLink';
import { matchesSearch } from '../search';
import { useSilentRefresh } from '../refresh/useSilentRefresh';
import type { AssetListItem, Assignment, Employee } from '../types';
import ModuleLink from '../components/ModuleLink';
import { useNotice } from '../notice/NoticeContext';
import { emptyAccessories, formatAccessories } from '../accessories';
import { ConditionCheckField, conditionPayload, type ConditionDraft } from '../components/ConditionCheck';

export default function Assignments() {
  const { canRead, canWrite } = useAuth();
  const { notify } = useNotice();
  const canEdit = canWrite('assignments');
  const [params] = useSearchParams();
  const [items, setItems] = useState<Assignment[]>([]);
  const [assets, setAssets] = useState<AssetListItem[]>([]);
  const [employees, setEmployees] = useState<Employee[]>([]);
  const [error, setError] = useState('');
  const [q, setQ] = useState('');
  const [showForm, setShowForm] = useState(canEdit && Boolean(params.get('asset_id')));
  const [form, setForm] = useState({
    asset_id: params.get('asset_id') || '',
    kind: 'employee' as AssignmentKind,
    employee_id: '',
    team_department: '',
    member_ids: [] as string[],
    assigned_date: todayIsoDate(),
    condition: '',
    remarks: '',
    accessories: emptyAccessories(),
  });
  const [check, setCheck] = useState<ConditionDraft | null>(null);

  async function load() {
    const [asns, available, emps] = await Promise.all([
      api<Assignment[]>('/api/assignments'),
      canRead('assets') || canWrite('assignments')
        ? api<AssetListItem[]>('/api/assets?status=AVAILABLE')
        : Promise.resolve([] as AssetListItem[]),
      canRead('employees') || canWrite('assignments')
        ? api<Employee[]>('/api/employees?status=Active')
        : Promise.resolve([] as Employee[]),
    ]);
    setItems(asns);
    setAssets(available);
    setEmployees(emps);
    setError('');
  }

  useEffect(() => {
    void load().catch((e) => setError(e.message));
  }, []);

  useSilentRefresh(() => load().catch(() => undefined));

  const visible = useMemo(
    () =>
      items.filter((a) =>
        matchesSearch(q, [
          a.assignment_code,
          a.asset_code,
          a.asset_type_name,
          a.brand,
          a.model,
          `${a.brand} ${a.model}`,
          a.employee_name,
          a.employee_code,
          a.team_department,
          a.assignment_kind === 'team' ? 'Team' : '',
          ...(a.members || []).map((m) => m.name),
          a.assigned_date,
          a.returned_date,
          a.is_current ? 'Current' : '',
          a.assigned_by,
        ]),
      ),
    [items, q],
  );

  const selectedAsset = assets.find((a) => String(a.id) === form.asset_id) ?? null;

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setError('');
    if (form.kind === 'employee' && !form.employee_id) {
      setError('Please select an employee');
      return;
    }
    if (form.kind === 'team') {
      if (!form.team_department) {
        setError('Please select a team');
        return;
      }
      if (form.member_ids.length === 0) {
        setError('Select at least one team member');
        return;
      }
    }
    try {
      const assetId = Number(form.asset_id);
      if (!Number.isInteger(assetId) || assetId <= 0) {
        setError('Please select an asset');
        return;
      }
      const memberIds = form.member_ids
        .map((id) => Number(id))
        .filter((id) => Number.isInteger(id) && id > 0);
      if (form.kind === 'team' && memberIds.length === 0) {
        setError('Select at least one team member');
        return;
      }
      const evidence = await conditionPayload(check, {
        assetId,
        stage: 'ISSUE',
        employeeId: form.kind === 'employee' ? Number(form.employee_id) : null,
      });
      const payload =
        form.kind === 'team'
          ? {
              asset_id: assetId,
              kind: 'team' as const,
              team_department: form.team_department,
              member_ids: memberIds,
              assigned_date: form.assigned_date,
              condition: form.condition || null,
              remarks: form.remarks || null,
              accessories: form.accessories,
              ...evidence,
            }
          : {
              asset_id: assetId,
              kind: 'employee' as const,
              employee_id: Number(form.employee_id),
              assigned_date: form.assigned_date,
              condition: form.condition || null,
              remarks: form.remarks || null,
              accessories: form.accessories,
              ...evidence,
            };
      const created = await api<Assignment>('/api/assignments', {
        method: 'POST',
        body: JSON.stringify(payload),
      });
      setShowForm(false);
      setCheck(null);
      setForm({
        asset_id: '',
        kind: 'employee',
        employee_id: '',
        team_department: '',
        member_ids: [],
        assigned_date: todayIsoDate(),
        condition: '',
        remarks: '',
        accessories: emptyAccessories(),
      });
      await load();
      notify(
        `${created.asset_code} assigned to ${created.employee_name || 'the selected holder'}.`,
        'Asset assigned',
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed');
    }
  }

  return (
    <div>
      <PageHeader
        title="Assignments"
        subtitle="Assign available assets to employees"
        actions={
          canEdit ? (
            <button
              type="button"
              className="btn primary"
              onClick={() => {
                setShowForm((v) => !v);
                setCheck(null);
              }}
            >
              {showForm ? 'Cancel' : 'Assign asset'}
            </button>
          ) : undefined
        }
      />
      {error ? <div className="alert error">{error}</div> : null}

      {showForm && canEdit ? (
        <form className="panel form-grid" onSubmit={onSubmit}>
          <label>
            Available asset
            <SearchableSelect
              required
              value={form.asset_id}
              placeholder="Select…"
              options={assets.map((a) => ({ value: String(a.id), label: assetSelectLabel(a) }))}
              onChange={(asset_id) => {
                setForm({ ...form, asset_id });
                setCheck(null);
              }}
            />
          </label>
          <AssignmentTarget
            employees={employees}
            kind={form.kind}
            employeeId={form.employee_id}
            teamDepartment={form.team_department}
            memberIds={form.member_ids}
            onKindChange={(kind) =>
              setForm((prev) => ({ ...prev, kind, employee_id: '', team_department: '', member_ids: [] }))
            }
            onEmployeeIdChange={(employee_id) => setForm((prev) => ({ ...prev, employee_id }))}
            onTeamDepartmentChange={(team_department) =>
              setForm((prev) => ({ ...prev, team_department, member_ids: [] }))
            }
            onMemberIdsChange={(member_ids) => setForm((prev) => ({ ...prev, member_ids }))}
          />
          <label>
            Assignment date
            <DateField
              required
              value={form.assigned_date}
              onChange={(assigned_date) => setForm({ ...form, assigned_date })}
            />
          </label>
          <label>
            Condition
            <select value={form.condition} onChange={(e) => setForm({ ...form, condition: e.target.value })}>
              <option value="">
                Keep current
                {selectedAsset ? ` (${selectedAsset.condition})` : ''}
              </option>
              {ASSET_CONDITIONS.map((value) => (
                <option key={value}>{value}</option>
              ))}
            </select>
          </label>
          <label className="full">
            Remarks
            <input value={form.remarks} onChange={(e) => setForm({ ...form, remarks: e.target.value })} />
          </label>
          <fieldset className="full">
            <legend>Accessories issued</legend>
            <div className="checkbox-row">
              {(
                [
                  ['charger', 'Charger'],
                  ['bag', 'Bag'],
                  ['mouse', 'Mouse'],
                ] as const
              ).map(([name, label]) => (
                <label key={name}>
                  <input
                    type="checkbox"
                    checked={form.accessories[name]}
                    onChange={(e) =>
                      setForm({
                        ...form,
                        accessories: { ...form.accessories, [name]: e.target.checked },
                      })
                    }
                  />
                  {label}
                </label>
              ))}
            </div>
          </fieldset>
          <ConditionCheckField
            assetId={form.asset_id ? Number(form.asset_id) : null}
            stage="ISSUE"
            employeeId={form.kind === 'employee' && form.employee_id ? Number(form.employee_id) : null}
            value={check}
            onChange={setCheck}
          />
          <div className="form-actions full">
            <button className="btn primary" type="submit">
              Assign
            </button>
          </div>
        </form>
      ) : null}

      <SearchBar
        value={q}
        onChange={setQ}
        placeholder="Search assignment, asset, employee, assigned, returned, by"
      />

      <section className="panel">
        <div className="panel-toolbar">
          <p className="muted page-stats-count">
            Showing {visible.length} of {items.length} assignment{items.length === 1 ? '' : 's'}
          </p>
        </div>
        <div className="table-scroll">
          <table className="assignments-table">
            <thead>
              <tr>
                <th>Assignment</th>
                <th>Asset</th>
                <th>Assigned to</th>
                <th>Assigned</th>
                <th>Returned</th>
                <th>By</th>
                <th>Accessories</th>
              </tr>
            </thead>
            <tbody>
              {visible.length === 0 ? (
                <tr>
                    <td colSpan={7} className="muted">
                    No assignments found.
                  </td>
                </tr>
              ) : (
                visible.map((a) => (
                  <TableRowLink key={a.id} module="assets" to={`/assets/${a.asset_id}`}>
                    <td className="col-code">{a.assignment_code}</td>
                    <td>
                      <ModuleLink module="assets" className="cell-primary" to={`/assets/${a.asset_id}`}>
                        {a.asset_code}
                      </ModuleLink>
                      <div className="cell-secondary">
                        {[formatAssetTypeName(a.asset_type_name), formatBrandModel(a.brand, a.model)]
                          .filter(Boolean)
                          .join(' · ')}
                      </div>
                    </td>
                    <td>
                      {a.assignment_kind === 'team' ? (
                        <>
                          <div className="cell-primary">Team {a.team_department}</div>
                          {(a.members || []).length > 0 ? (
                            <div className="cell-secondary">
                              {(a.members || []).length} member{(a.members || []).length === 1 ? '' : 's'}
                            </div>
                          ) : null}
                        </>
                      ) : (
                        <>
                          <div className="cell-primary">{a.employee_name || '—'}</div>
                          {a.employee_code ? <div className="cell-secondary">{a.employee_code}</div> : null}
                        </>
                      )}
                    </td>
                    <td className="col-date">{formatDisplayDate(a.assigned_date)}</td>
                    <td className="col-date">
                      {a.returned_date ? (
                        formatDisplayDate(a.returned_date)
                      ) : a.is_current ? (
                        <span className="badge badge-green">Current</span>
                      ) : (
                        '—'
                      )}
                    </td>
                    <td>{a.assigned_by || '—'}</td>
                    <td>{formatAccessories(a.accessories)}</td>
                  </TableRowLink>
                ))
              )}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
