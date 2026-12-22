import { useEffect, useMemo, useState, type CSSProperties, type FormEvent } from 'react';
import { Link } from 'react-router-dom';
import { api } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import DateField from '../components/DateField';
import { IconEdit, IconTrash } from '../components/icons';
import FilterMenu from '../components/FilterMenu';
import PageHeader from '../components/PageHeader';
import SearchBar from '../components/SearchBar';
import StatusBadge from '../components/StatusBadge';
import TableRowLink from '../components/TableRowLink';
import { matchesSearch } from '../search';
import { useSilentRefresh } from '../refresh/useSilentRefresh';
import type { Employee } from '../types';
import { useNotice } from '../notice/NoticeContext';
import { WORK_DEVICE_OPTIONS, workDeviceLabel } from '../workDevice';

function IconPeople() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <circle cx="9" cy="8" r="3" />
      <path d="M3.8 18.5a5.2 5.2 0 0 1 10.4 0M16.8 11.2a2.8 2.8 0 1 0-1-5.4M20.5 18.5a4.8 4.8 0 0 0-3.8-4.7" />
    </svg>
  );
}

function IconCheck() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M20 7.5 9.75 17.2 4.5 12.2" />
    </svg>
  );
}

function IconInactive() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <circle cx="12" cy="12" r="8" />
      <path d="M8 12h8" />
    </svg>
  );
}

function IconDepartments() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M4.5 20V7.5L12 4l7.5 3.5V20" />
      <path d="M9 20v-5h6v5M4.5 20h15" />
    </svg>
  );
}

function IconLocation() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M12 21s6.5-5.4 6.5-10.2A6.5 6.5 0 0 0 5.5 10.8C5.5 15.6 12 21 12 21Z" />
      <circle cx="12" cy="10.5" r="2.2" />
    </svg>
  );
}

const emptyForm = {
  employee_code: '',
  name: '',
  email: '',
  department: '',
  designation: '',
  location: '',
  joining_date: '',
  status: 'Active',
  work_device: '',
};

function toForm(emp: Employee) {
  return {
    employee_code: emp.employee_code,
    name: emp.name,
    email: emp.email,
    department: emp.department,
    designation: emp.designation,
    location: emp.location,
    joining_date: emp.joining_date ? emp.joining_date.slice(0, 10) : '',
    status: emp.status,
    work_device: emp.work_device || '',
  };
}

function holdsAssets(emp: Employee | undefined) {
  return Boolean(emp?.has_assigned_assets);
}

function canDeleteEmployee(emp: Employee) {
  return !holdsAssets(emp) && emp.status !== 'Active';
}

type BlockDialog =
  | { type: 'status-assigned'; employee: Employee }
  | { type: 'delete-assigned'; employee: Employee }
  | { type: 'delete-active'; employee: Employee };

export default function Employees() {
  const { canWrite } = useAuth();
  const { notify } = useNotice();
  const canEdit = canWrite('employees');
  const [items, setItems] = useState<Employee[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [q, setQ] = useState('');
  const [statusFilter, setStatusFilter] = useState('');
  const [locationFilter, setLocationFilter] = useState('');
  const [assignedFilter, setAssignedFilter] = useState('');
  const [deviceFilter, setDeviceFilter] = useState('');
  const [showForm, setShowForm] = useState(false);
  const [editingId, setEditingId] = useState<number | null>(null);
  const [form, setForm] = useState(emptyForm);
  const [error, setError] = useState('');
  const [pendingDelete, setPendingDelete] = useState<Employee | null>(null);
  const [blockDialog, setBlockDialog] = useState<BlockDialog | null>(null);
  const [deleting, setDeleting] = useState(false);

  async function load() {
    setItems(await api<Employee[]>('/api/employees'));
    setLoaded(true);
    setError('');
  }

  useEffect(() => {
    void load().catch((e) => setError(e.message));
  }, []);

  useSilentRefresh(() => load().catch(() => undefined));

  const stats = useMemo(() => {
    let active = 0;
    let inactive = 0;
    let assigned = 0;
    let unassigned = 0;
    const departments = new Set<string>();
    const locationCounts = new Map<string, number>();
    for (const emp of items) {
      if (emp.status === 'Active') active += 1;
      else inactive += 1;
      if (emp.has_assigned_assets) assigned += 1;
      else unassigned += 1;
      const department = emp.department.trim();
      if (department) departments.add(department);
      const location = emp.location.trim();
      if (location) locationCounts.set(location, (locationCounts.get(location) ?? 0) + 1);
    }
    const locations = [...locationCounts.keys()].sort((a, b) => a.localeCompare(b));
    const departmentNames = [...departments].sort((a, b) => a.localeCompare(b));
    return {
      total: items.length,
      active,
      inactive,
      assigned,
      unassigned,
      departments: departments.size,
      departmentNames,
      locations,
      locationCounts,
    };
  }, [items]);

  useEffect(() => {
    if (locationFilter && !stats.locationCounts.has(locationFilter)) {
      setLocationFilter('');
    }
  }, [locationFilter, stats.locationCounts]);

  const selectedLocationCount = locationFilter ? (stats.locationCounts.get(locationFilter) ?? 0) : stats.locations.length;

  const locationOptions = useMemo(
    () => [
      { value: '', label: 'All locations' },
      ...stats.locations.map((location) => ({ value: location, label: location })),
    ],
    [stats.locations],
  );

  const editingEmployee = editingId ? items.find((emp) => emp.id === editingId) : undefined;
  const editingHoldsAssets = holdsAssets(editingEmployee);

  const visible = useMemo(
    () =>
      items.filter((emp) => {
        if (statusFilter && emp.status !== statusFilter) return false;
        if (locationFilter && emp.location.trim() !== locationFilter) return false;
        if (assignedFilter === 'assigned' && !emp.has_assigned_assets) return false;
        if (assignedFilter === 'unassigned' && emp.has_assigned_assets) return false;
        if (deviceFilter && (emp.work_device || '') !== deviceFilter) return false;
        return matchesSearch(q, [
          emp.employee_code,
          emp.name,
          emp.department,
          emp.designation,
          emp.location,
          emp.status,
          workDeviceLabel(emp.work_device),
        ]);
      }),
    [items, q, statusFilter, locationFilter, assignedFilter, deviceFilter],
  );

  function clearListFilters() {
    setStatusFilter('');
    setLocationFilter('');
    setAssignedFilter('');
    setDeviceFilter('');
  }

  function setOrClearStatus(next: string) {
    setStatusFilter((current) => (current === next ? '' : next));
  }

  function closeForm() {
    setShowForm(false);
    setEditingId(null);
    setForm(emptyForm);
  }

  function startCreate() {
    if (showForm && editingId === null) {
      closeForm();
      return;
    }
    setError('');
    setEditingId(null);
    setForm(emptyForm);
    setShowForm(true);
  }

  function startEdit(emp: Employee) {
    setError('');
    setEditingId(emp.id);
    setForm(toForm(emp));
    setShowForm(true);
  }

  function onStatusChange(value: string) {
    if (value === 'Inactive' && editingEmployee && editingHoldsAssets) {
      setBlockDialog({ type: 'status-assigned', employee: editingEmployee });
      return;
    }
    setForm({ ...form, status: value });
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setError('');
    if (editingEmployee && editingHoldsAssets && form.status === 'Inactive') {
      setBlockDialog({ type: 'status-assigned', employee: editingEmployee });
      return;
    }
    if (!form.work_device) {
      setError('Choose whether this employee uses a personal asset, a client device, or a company asset.');
      return;
    }
    const payload = {
      ...form,
      joining_date: form.joining_date || null,
      work_device: form.work_device,
    };
    const label = form.name.trim();
    const wasEditing = Boolean(editingId);
    try {
      if (editingId) {
        await api(`/api/employees/${editingId}`, {
          method: 'PUT',
          body: JSON.stringify(payload),
        });
      } else {
        await api('/api/employees', {
          method: 'POST',
          body: JSON.stringify(payload),
        });
      }
      closeForm();
      await load();
      notify(
        wasEditing ? `Changes to ${label} saved.` : `${label} is now on the employee register.`,
        wasEditing ? 'Employee updated' : 'Employee registered',
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed');
    }
  }

  function requestDelete(emp: Employee) {
    setError('');
    if (holdsAssets(emp)) {
      setBlockDialog({ type: 'delete-assigned', employee: emp });
      return;
    }
    if (emp.status === 'Active') {
      setBlockDialog({ type: 'delete-active', employee: emp });
      return;
    }
    setPendingDelete(emp);
  }

  async function confirmDelete() {
    if (!pendingDelete || !canDeleteEmployee(pendingDelete)) return;
    setDeleting(true);
    setError('');
    try {
      await api(`/api/employees/${pendingDelete.id}`, { method: 'DELETE' });
      if (editingId === pendingDelete.id) closeForm();
      const removed = pendingDelete.name;
      setPendingDelete(null);
      await load();
      notify(`${removed} was removed from the employee register.`, 'Employee removed');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed');
      setPendingDelete(null);
    } finally {
      setDeleting(false);
    }
  }

  return (
    <div>
      <PageHeader
        title="Employees"
        subtitle="People who can hold assets"
        actions={
          canEdit ? (
            <button type="button" className="btn primary" onClick={startCreate}>
              {showForm && editingId === null ? 'Cancel' : 'Add employee'}
            </button>
          ) : undefined
        }
      />
      {error && !showForm ? <div className="alert error">{error}</div> : null}

      <section
        className="page-stats"
        aria-label="Employee summary"
        style={{ '--stat-cols': assignedFilter ? 6 : 5 } as CSSProperties}
      >
        {[
          {
            key: 'total',
            label: 'Total employees',
            hint: 'People on record',
            value: stats.total,
            icon: <IconPeople />,
            extra: '',
            onClick: clearListFilters,
            selected: statusFilter === '' && locationFilter === '' && assignedFilter === '',
          },
          {
            key: 'active',
            label: 'Active',
            hint: 'Can hold assets',
            value: stats.active,
            icon: <IconCheck />,
            extra: '',
            onClick: () => setOrClearStatus('Active'),
            selected: statusFilter === 'Active',
          },
          {
            key: 'inactive',
            label: 'Inactive',
            hint: 'Not currently active',
            value: stats.inactive,
            icon: <IconInactive />,
            extra: '',
            onClick: () => setOrClearStatus('Inactive'),
            selected: statusFilter === 'Inactive',
          },
        ].map((card) => (
          <button
            type="button"
            key={card.key}
            className={`dash-stat ${card.extra}${card.selected ? ' is-selected' : ''}`.trim()}
            onClick={card.onClick}
            aria-pressed={card.selected}
          >
            <span className="dash-stat-top">
              <span className="dash-stat-icon">{card.icon}</span>
              <span className="dash-stat-label">{card.label}</span>
            </span>
            <strong>{loaded ? card.value : '—'}</strong>
            <small className="dash-stat-hint">{card.hint}</small>
          </button>
        ))}
        <article className="dash-stat">
          <span className="dash-stat-top">
            <span className="dash-stat-icon">
              <IconDepartments />
            </span>
            <span className="dash-stat-label">Departments</span>
          </span>
          <strong>{loaded ? stats.departments : '—'}</strong>
          <small className="dash-stat-hint">Teams represented</small>
        </article>
        <article className={`dash-stat${locationFilter ? ' is-selected' : ''}`}>
          <span className="dash-stat-top">
            <span className="dash-stat-icon">
              <IconLocation />
            </span>
            <span className="dash-stat-label">Locations</span>
          </span>
          <strong>{loaded ? selectedLocationCount : '—'}</strong>
          <FilterMenu
            label="Location"
            value={locationFilter}
            options={locationOptions}
            disabled={!loaded}
            compact
            onChange={setLocationFilter}
          />
        </article>
        {assignedFilter ? (
          <article className="dash-stat is-selected">
            <span className="dash-stat-top">
              <span className="dash-stat-icon">
                {assignedFilter === 'assigned' ? <IconCheck /> : <IconInactive />}
              </span>
              <span className="dash-stat-label">
                {assignedFilter === 'assigned' ? 'Assigned assets' : 'No assigned assets'}
              </span>
            </span>
            <strong>
              {loaded ? (assignedFilter === 'assigned' ? stats.assigned : stats.unassigned) : '—'}
            </strong>
            <small className="dash-stat-hint">
              {assignedFilter === 'assigned' ? 'Employees currently holding assets' : 'Employees with nothing assigned'}
            </small>
          </article>
        ) : null}
      </section>

      {showForm ? (
        <div className="modal-backdrop" onClick={closeForm}>
          <div
            className="modal form-modal"
            role="dialog"
            aria-modal="true"
            aria-labelledby="employee-form-title"
            onClick={(e) => e.stopPropagation()}
          >
            <h3 id="employee-form-title">{editingId ? 'Edit employee' : 'Add employee'}</h3>
            {error ? <div className="alert error">{error}</div> : null}
            <form className="form-grid" onSubmit={onSubmit}>
              <label>
                Employee code
                <input
                  required
                  value={form.employee_code}
                  onChange={(e) => setForm({ ...form, employee_code: e.target.value })}
                  placeholder="e.g. EMP00125"
                />
              </label>
              {(['name', 'email', 'department', 'designation', 'location'] as const).map((field) => (
                <label key={field}>
                  {field.replace('_', ' ')}
                  <input
                    required={field !== 'location'}
                    value={form[field]}
                    onChange={(e) => setForm({ ...form, [field]: e.target.value })}
                    // Suggest names already in use, so a department or location keeps one spelling.
                    list={field === 'department' ? 'known-departments' : field === 'location' ? 'known-locations' : undefined}
                  />
                </label>
              ))}
              <datalist id="known-departments">
                {stats.departmentNames.map((name) => (
                  <option key={name} value={name} />
                ))}
              </datalist>
              <datalist id="known-locations">
                {stats.locations.map((name) => (
                  <option key={name} value={name} />
                ))}
              </datalist>
              <label>
                Joining date
                <DateField
                  value={form.joining_date}
                  onChange={(joining_date) => setForm({ ...form, joining_date })}
                />
              </label>
              <label>
                Work device
                <select
                  required
                  value={form.work_device}
                  onChange={(e) => setForm({ ...form, work_device: e.target.value })}
                >
                  <option value="">Select</option>
                  {WORK_DEVICE_OPTIONS.map((option) => (
                    <option key={option.value} value={option.value}>
                      {option.label}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Status
                <select value={form.status} onChange={(e) => onStatusChange(e.target.value)}>
                  <option>Active</option>
                  <option>Inactive</option>
                </select>
                {editingHoldsAssets ? (
                  <small className="muted">Return assigned assets before setting this employee Inactive.</small>
                ) : null}
              </label>
              <div className="form-actions full">
                <button className="btn primary" type="submit">
                  {editingId ? 'Update' : 'Save'}
                </button>
                <button className="btn" type="button" onClick={closeForm}>
                  Cancel
                </button>
              </div>
            </form>
          </div>
        </div>
      ) : null}

      <SearchBar
        value={q}
        onChange={setQ}
        placeholder="Search code, name, department, designation, location, status, work device"
      >
        <FilterMenu
          label="Work device"
          value={deviceFilter}
          disabled={!loaded}
          options={[
            { value: '', label: 'All' },
            { value: 'PERSONAL', label: 'Personal laptop' },
            { value: 'CLIENT', label: 'Given by client company' },
            { value: 'COMPANY', label: 'Company asset' },
          ]}
          onChange={setDeviceFilter}
        />
        <FilterMenu
          label="Assets"
          value={assignedFilter}
          disabled={!loaded}
          options={[
            { value: '', label: 'All' },
            { value: 'assigned', label: 'Assigned assets' },
            { value: 'unassigned', label: 'No assigned assets' },
          ]}
          onChange={setAssignedFilter}
        />
      </SearchBar>

      <section className="panel">
        <div className="panel-toolbar">
          <p className="muted page-stats-count">
            {loaded
              ? `Showing ${visible.length} of ${stats.total} employee${stats.total === 1 ? '' : 's'}`
              : 'Loading employees…'}
          </p>
        </div>
        <div className="table-scroll">
        <table className="employees-table">
          <thead>
            <tr>
              <th>Code</th>
              <th>Name</th>
              <th>Department</th>
              <th>Work device</th>
              <th>Assigned</th>
              <th>Location</th>
              <th>Status</th>
              {canEdit ? <th className="col-actions">Actions</th> : null}
            </tr>
          </thead>
          <tbody>
            {visible.length === 0 ? (
              <tr>
                <td colSpan={canEdit ? 8 : 7} className="muted">
                  No employees found.
                </td>
              </tr>
            ) : (
              visible.map((emp) => (
                <TableRowLink key={emp.id} to={`/employees/${emp.id}`}>
                  <td>
                    <Link to={`/employees/${emp.id}`}>{emp.employee_code}</Link>
                  </td>
                  <td>{emp.name}</td>
                  <td>{emp.department}</td>
                  <td>
                    {emp.work_device ? (
                      <StatusBadge status={emp.work_device} />
                    ) : (
                      <span className="muted">—</span>
                    )}
                  </td>
                  <td>
                    <StatusBadge status={emp.has_assigned_assets ? 'Assigned' : 'Not assigned'} />
                  </td>
                  <td>{emp.location || '—'}</td>
                  <td>
                    <StatusBadge status={emp.status} />
                  </td>
                  {canEdit ? (
                    <td className="col-actions">
                      <div className="table-actions">
                        <button
                          type="button"
                          className="icon-btn edit"
                          title="Edit"
                          aria-label={`Edit ${emp.name}`}
                          onClick={() => startEdit(emp)}
                        >
                          <IconEdit />
                        </button>
                        <button
                          type="button"
                          className="icon-btn delete"
                          title="Delete"
                          aria-label={`Delete ${emp.name}`}
                          onClick={() => requestDelete(emp)}
                        >
                          <IconTrash />
                        </button>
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

      {blockDialog ? (
        <div className="modal-backdrop" onClick={() => setBlockDialog(null)}>
          <div
            className="modal confirm-modal"
            role="dialog"
            aria-modal="true"
            aria-labelledby="employee-block-title"
            onClick={(e) => e.stopPropagation()}
          >
            <p className="confirm-kicker">Asset Management</p>
            {blockDialog.type === 'status-assigned' ? (
              <>
                <h3 id="employee-block-title">Cannot set this employee Inactive</h3>
                <p>
                  {blockDialog.employee.name} ({blockDialog.employee.employee_code}) still has assigned
                  assets. Return those assets first, then you can change their status to Inactive.
                </p>
              </>
            ) : blockDialog.type === 'delete-assigned' ? (
              <>
                <h3 id="employee-block-title">Cannot delete this employee</h3>
                <p>
                  {blockDialog.employee.name} ({blockDialog.employee.employee_code}) still has assigned
                  assets. Return those assets first, then set their status to Inactive. Only then can
                  they be removed.
                </p>
              </>
            ) : (
              <>
                <h3 id="employee-block-title">Cannot delete this employee</h3>
                <p>
                  {blockDialog.employee.name} ({blockDialog.employee.employee_code}) is still{' '}
                  <strong>Active</strong>. Change their status to Inactive first, then you can remove
                  them from the list.
                </p>
              </>
            )}
            <div className="form-actions">
              <button type="button" className="btn primary" onClick={() => setBlockDialog(null)}>
                OK
              </button>
            </div>
          </div>
        </div>
      ) : null}

      {pendingDelete ? (
        <div className="modal-backdrop" onClick={() => !deleting && setPendingDelete(null)}>
          <div
            className="modal confirm-modal"
            role="dialog"
            aria-modal="true"
            aria-labelledby="employee-delete-title"
            onClick={(e) => e.stopPropagation()}
          >
            <p className="confirm-kicker">Asset Management</p>
            <h3 id="employee-delete-title">Remove employee</h3>
            <p>
              Remove <strong>{pendingDelete.name}</strong> ({pendingDelete.employee_code}) from Asset
              Management? Use this for a record added by mistake. An employee who has held assets is
              kept as Inactive so asset history and reports still show who had what.
            </p>
            <div className="form-actions">
              <button type="button" className="btn" disabled={deleting} onClick={() => setPendingDelete(null)}>
                Cancel
              </button>
              <button type="button" className="btn danger" disabled={deleting} onClick={() => void confirmDelete()}>
                {deleting ? 'Removing…' : 'Remove'}
              </button>
            </div>
          </div>
        </div>
      ) : null}
    </div>
  );
}
