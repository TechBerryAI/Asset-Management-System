import { useEffect, useMemo, useState, type FormEvent } from 'react';
import { api } from '../../api/client';
import { useAuth } from '../../auth/AuthContext';
import { DEPARTMENTS, DEPARTMENT_ACCESS, MODULES, accessOptionsFor } from '../../auth/access';
import ConfirmDialog from '../ConfirmDialog';
import SearchBar from '../SearchBar';
import { IconEdit, IconEye, IconEyeOff, IconTrash } from '../icons';
import StatusBadge from '../StatusBadge';
import { matchesSearch } from '../../search';
import { useSilentRefresh } from '../../refresh/useSilentRefresh';
import type { AccessLevel, Department, ModuleKey, User } from '../../types';
import { useNotice } from '../../notice/NoticeContext';
import { PASSWORD_RULES } from '../../format';

type AccessMap = Record<ModuleKey, AccessLevel | 'none'>;

function emptyAccess(): AccessMap {
  return MODULES.reduce((acc, mod) => {
    acc[mod.key] = 'none';
    return acc;
  }, {} as AccessMap);
}

function departmentAccess(department: Department | ''): AccessMap {
  return department ? { ...emptyAccess(), ...DEPARTMENT_ACCESS[department].permissions } : emptyAccess();
}

function fromUser(user: User): AccessMap {
  const next = emptyAccess();
  for (const mod of MODULES) {
    const level = String(user.permissions?.[mod.key] ?? '');
    if (level === 'write' || level === 'both') next[mod.key] = 'write';
    else if (level === 'read') next[mod.key] = 'read';
  }
  return next;
}

function compact(access: AccessMap): Partial<Record<ModuleKey, AccessLevel>> {
  const out: Partial<Record<ModuleKey, AccessLevel>> = {};
  for (const mod of MODULES) {
    const level = access[mod.key];
    if (level !== 'none') out[mod.key] = level;
  }
  return out;
}

function accessLabel(user: User) {
  if (user.role === 'Admin') return 'All modules';
  let read = 0;
  let write = 0;
  for (const mod of MODULES) {
    const level = String(user.permissions?.[mod.key] ?? '');
    if (level === 'write' || level === 'both') write += 1;
    else if (level === 'read') read += 1;
  }
  if (!read && !write) return 'None';
  const parts: string[] = [];
  if (write) parts.push(`${write} write`);
  if (read) parts.push(`${read} read`);
  return parts.join(', ');
}

function AccessFields({
  value,
  onChange,
}: {
  value: AccessMap;
  onChange: (next: AccessMap) => void;
}) {
  return (
    <div className="full">
      <table className="settings-access-table">
        <thead>
          <tr>
            <th>Module</th>
            <th>Access</th>
          </tr>
        </thead>
        <tbody>
          {MODULES.map((mod) => (
            <tr key={mod.key}>
              <td>
                {mod.label}
                {mod.within ? <small className="muted module-within">in {mod.within}</small> : null}
              </td>
              <td>
                <select
                  className="settings-access-select"
                  value={value[mod.key]}
                  onChange={(e) =>
                    onChange({ ...value, [mod.key]: e.target.value as AccessLevel | 'none' })
                  }
                >
                  {accessOptionsFor(mod.key).map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </select>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="muted">Write includes Read. None hides the module from that user.</p>
    </div>
  );
}

function DepartmentField({
  value,
  onChange,
  designation,
  onDesignation,
}: {
  value: Department | '';
  onChange: (next: Department | '') => void;
  designation: string;
  onDesignation: (next: string) => void;
}) {
  return (
    <div className="full department-field">
      <label>
        Department
        <select value={value} onChange={(e) => onChange(e.target.value as Department | '')}>
          <option value="">No department</option>
          {DEPARTMENTS.map((d) => (
            <option key={d} value={d}>
              {d}
            </option>
          ))}
        </select>
      </label>
      <p className="muted">
        {value
          ? `${DEPARTMENT_ACCESS[value].summary} Their approval requests follow the ${value} chain.`
          : 'Pick a department to fill in its default access and approval chain.'}
      </p>
      <label>
        Designation (optional)
        <input
          value={designation}
          maxLength={60}
          placeholder="e.g. CEO. The CEO decides the Management approval step."
          onChange={(e) => onDesignation(e.target.value)}
        />
      </label>
    </div>
  );
}

export default function AccountsPanel() {
  const { user: me, refresh } = useAuth();
  const { notify } = useNotice();
  const [accounts, setAccounts] = useState<User[]>([]);
  const [error, setError] = useState('');
  const [showForm, setShowForm] = useState(false);
  const [editing, setEditing] = useState<User | null>(null);
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [isActive, setIsActive] = useState(true);
  const [role, setRole] = useState<'Admin' | 'User'>('User');
  const [access, setAccess] = useState<AccessMap>(emptyAccess);
  const [department, setDepartment] = useState<Department | ''>('');
  const [designation, setDesignation] = useState('');
  const [saving, setSaving] = useState(false);
  const [confirmAdmin, setConfirmAdmin] = useState(false);
  const [pendingDelete, setPendingDelete] = useState<User | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [q, setQ] = useState('');

  async function load() {
    const rows = await api<User[]>('/api/users');
    setAccounts(rows);
    setError('');
  }

  useEffect(() => {
    void load().catch((err) => setError(err instanceof Error ? err.message : 'Failed to load accounts'));
  }, []);

  useSilentRefresh(() => load().catch(() => undefined));

  const visible = useMemo(
    () =>
      accounts.filter((account) =>
        matchesSearch(q, [
          account.full_name,
          account.email,
          account.role,
          account.department ?? '',
          account.is_active ? 'Active' : 'Inactive',
          accessLabel(account),
        ]),
      ),
    [accounts, q],
  );

  // An Admin cannot lock themselves out: their own role and status are changed by another Admin.
  const editingSelf = editing != null && editing.id === me?.id;

  function closeForm() {
    setShowForm(false);
    setEditing(null);
    setName('');
    setEmail('');
    setPassword('');
    setShowPassword(false);
    setIsActive(true);
    setRole('User');
    setAccess(emptyAccess());
    setDepartment('');
    setDesignation('');
  }

  function startCreate() {
    if (showForm && !editing) {
      closeForm();
      return;
    }
    setError('');
    setEditing(null);
    setName('');
    setEmail('');
    setPassword('');
    setIsActive(true);
    setRole('User');
    setAccess(emptyAccess());
    setDepartment('');
    setDesignation('');
    setShowForm(true);
  }

  function startEdit(user: User) {
    setError('');
    setEditing(user);
    setName(user.full_name);
    setEmail(user.email);
    setPassword('');
    setIsActive(user.is_active);
    setRole(user.role === 'Admin' ? 'Admin' : 'User');
    setAccess(fromUser(user));
    setDepartment(user.department ?? '');
    setDesignation(user.designation ?? '');
    setShowForm(true);
    window.scrollTo({ top: 0, behavior: 'smooth' });
  }

  // Choosing a department fills the access table with what that department works with.
  function chooseDepartment(next: Department | '') {
    setDepartment(next);
    setAccess(departmentAccess(next));
  }

  const makingAdmin = role === 'Admin' && (!editing || editing.role !== 'Admin');
  const adminCandidate = editing ? editing.full_name : name.trim() || 'This account';

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    setError('');
    // Giving someone Admin is confirmed first; everything else saves straight away.
    if (makingAdmin) {
      setConfirmAdmin(true);
      return;
    }
    void save();
  }

  async function save() {
    setConfirmAdmin(false);
    setSaving(true);
    const who = editing ? editing.full_name : name.trim();
    try {
      if (editing) {
        await api(`/api/users/${editing.id}`, {
          method: 'PUT',
          body: JSON.stringify(
            editingSelf
              ? {}
              : {
                  is_active: isActive,
                  role,
                  department: department || null,
                  designation: designation.trim() || null,
                  permissions: role === 'Admin' ? undefined : compact(access),
                },
          ),
        });
        notify(`Changes to ${who}'s account saved.`);
      } else {
        await api('/api/users', {
          method: 'POST',
          body: JSON.stringify({
            full_name: name.trim(),
            email: email.trim(),
            password,
            role,
            department: department || null,
            designation: designation.trim() || null,
            permissions: role === 'Admin' ? {} : compact(access),
          }),
        });
        notify(`Account for ${who} created. They can sign in with the password you set.`);
      }
      closeForm();
      await load();
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not save account');
    } finally {
      setSaving(false);
    }
  }

  function onDelete(account: User) {
    if (account.id === me?.id) {
      setError('You cannot delete your own account.');
      return;
    }
    setError('');
    setPendingDelete(account);
  }

  async function confirmDelete() {
    if (!pendingDelete) return;
    const account = pendingDelete;
    setDeleting(true);
    try {
      await api(`/api/users/${account.id}`, { method: 'DELETE' });
      if (editing?.id === account.id) closeForm();
      notify(`Account for ${account.full_name} deleted.`);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not delete account');
    } finally {
      setDeleting(false);
      setPendingDelete(null);
    }
  }

  return (
    <>
      {error ? <div className="alert error">{error}</div> : null}

      <div className="panel-toolbar">
        <h2>Users</h2>
        <button type="button" className="btn primary" onClick={startCreate}>
          {showForm && !editing ? 'Cancel' : 'Add account'}
        </button>
      </div>

      {showForm ? (
        <form className="panel form-grid" onSubmit={onSubmit} autoComplete="off">
          <h2 className="full">{editing ? `Edit ${editing.full_name}` : 'Add account'}</h2>
          {editing ? (
            <>
              <label>
                Name
                <input value={name} disabled />
              </label>
              <label>
                Email
                <input value={email} disabled />
              </label>
              <label>
                Status
                <select
                  value={isActive ? 'Active' : 'Inactive'}
                  disabled={editingSelf}
                  onChange={(e) => setIsActive(e.target.value === 'Active')}
                >
                  <option>Active</option>
                  <option>Inactive</option>
                </select>
              </label>
              <label>
                Role
                <select
                  value={role}
                  disabled={editingSelf}
                  onChange={(e) => setRole(e.target.value === 'Admin' ? 'Admin' : 'User')}
                >
                  <option value="User">User</option>
                  <option value="Admin">Admin</option>
                </select>
              </label>
              {editingSelf ? (
                <p className="muted full">This is your account. Another Admin must change your role, status or department.</p>
              ) : null}
              {role === 'Admin' ? (
                <p className="muted full">Admins have read and write access to every module and manage accounts.</p>
              ) : (
                <>
                  {editing?.role === 'Admin' ? (
                    <div className="alert warning full" role="status">
                      {editing.full_name} will no longer be an Admin. Choose exactly what they can read and write
                      below; modules left at None are hidden from them.
                    </div>
                  ) : null}
                  <DepartmentField value={department} onChange={chooseDepartment} designation={designation} onDesignation={setDesignation} />
                  <AccessFields value={access} onChange={setAccess} />
                </>
              )}
            </>
          ) : (
            <>
              <label>
                Full name
                <input
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  autoComplete="off"
                  name="created_user_name"
                  required
                />
              </label>
              <label>
                Email
                <input
                  type="email"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  autoComplete="off"
                  name="created_user_email"
                  required
                />
              </label>
              <div className="field-with-hint">
              <label>
                Password
                <span className="password-field">
                  <input
                    type={showPassword ? 'text' : 'password'}
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    autoComplete="new-password"
                    name="created_user_password"
                    minLength={8}
                    aria-describedby="new-account-password-rules"
                    required
                  />
                  <button
                    type="button"
                    className="password-toggle"
                    onClick={() => setShowPassword((v) => !v)}
                    aria-label={showPassword ? 'Hide password' : 'Show password'}
                  >
                    {showPassword ? <IconEyeOff /> : <IconEye />}
                  </button>
                </span>
              </label>
              <small id="new-account-password-rules" className="muted field-hint">
                {PASSWORD_RULES}
              </small>
              </div>
              <label>
                Role
                <select value={role} onChange={(e) => setRole(e.target.value === 'Admin' ? 'Admin' : 'User')}>
                  <option value="User">User</option>
                  <option value="Admin">Admin</option>
                </select>
              </label>
              {role === 'Admin' ? (
                <p className="muted full">Admins have read and write access to every module and manage accounts.</p>
              ) : (
                <>
                  <DepartmentField value={department} onChange={chooseDepartment} designation={designation} onDesignation={setDesignation} />
                  <AccessFields value={access} onChange={setAccess} />
                </>
              )}
            </>
          )}
          <div className="form-actions">
            <button className="btn primary" type="submit" disabled={saving}>
              {editing ? 'Save' : 'Create account'}
            </button>
            <button className="btn" type="button" onClick={closeForm}>
              Cancel
            </button>
          </div>
        </form>
      ) : null}

      <SearchBar
        value={q}
        onChange={setQ}
        placeholder="Search name, email, role, status, access"
      />

      <section className="panel">
        <div className="table-scroll">
        <table className="accounts-table">
          <thead>
            <tr>
              <th>Name</th>
              <th>Email</th>
              <th>Role</th>
              <th>Department</th>
              <th>Status</th>
              <th>Access</th>
              <th className="col-actions">Actions</th>
            </tr>
          </thead>
          <tbody>
            {visible.length === 0 ? (
              <tr>
                <td colSpan={7} className="muted">
                  No accounts found.
                </td>
              </tr>
            ) : (
              visible.map((account) => (
                <tr key={account.id}>
                  <td>{account.full_name}</td>
                  <td>{account.email}</td>
                  <td>
                    <StatusBadge status={account.role} />
                  </td>
                  <td>
                    {account.department ?? '—'}
                    {account.designation ? <small className="muted"> · {account.designation}</small> : null}
                  </td>
                  <td>
                    <StatusBadge status={account.is_active ? 'Active' : 'Inactive'} />
                  </td>
                  <td>{accessLabel(account)}</td>
                  <td className="col-actions">
                    <div className="table-actions">
                      <button
                        type="button"
                        className="icon-btn edit"
                        title="Edit"
                        aria-label={`Edit ${account.full_name}`}
                        onClick={() => startEdit(account)}
                      >
                        <IconEdit />
                      </button>
                      <button
                        type="button"
                        className="icon-btn delete"
                        title={account.id === me?.id ? 'You cannot delete your own account' : 'Delete'}
                        aria-label={`Delete ${account.full_name}`}
                        disabled={account.id === me?.id}
                        onClick={() => onDelete(account)}
                      >
                        <IconTrash />
                      </button>
                    </div>
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
        </div>
      </section>

      {confirmAdmin ? (
        <ConfirmDialog
          title="Make this account an Admin?"
          confirmLabel={editing ? 'Make Admin' : 'Create Admin'}
          tone="primary"
          onConfirm={() => void save()}
          onCancel={() => setConfirmAdmin(false)}
        >
          <p>
            <strong>{adminCandidate}</strong> will have full read and write access to every module, and can add,
            change and delete accounts, including other Admins.
          </p>
        </ConfirmDialog>
      ) : null}

      {pendingDelete ? (
        <ConfirmDialog
          title="Delete account"
          confirmLabel="Delete account"
          busyLabel="Deleting…"
          busy={deleting}
          onConfirm={() => void confirmDelete()}
          onCancel={() => setPendingDelete(null)}
        >
          <p>
            Delete the login for <strong>{pendingDelete.full_name}</strong> ({pendingDelete.email})? They will no
            longer be able to sign in. Asset history they recorded keeps their name. This cannot be undone.
          </p>
        </ConfirmDialog>
      ) : null}
    </>
  );
}
