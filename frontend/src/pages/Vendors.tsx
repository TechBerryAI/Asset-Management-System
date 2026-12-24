import { useEffect, useMemo, useState, type FormEvent } from 'react';
import { Link } from 'react-router-dom';
import { api } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import { IconEdit, IconTrash } from '../components/icons';
import PageHeader from '../components/PageHeader';
import SearchBar from '../components/SearchBar';
import StatusBadge from '../components/StatusBadge';
import TableRowLink from '../components/TableRowLink';
import { matchesSearch } from '../search';
import { useSilentRefresh } from '../refresh/useSilentRefresh';
import type { Vendor } from '../types';
import { useNotice } from '../notice/NoticeContext';
import { PurchaseEmailDialog } from '../components/VendorEmail';

const emptyForm = {
  name: '',
  contact_person: '',
  email: '',
  phone: '',
  address: '',
  gst_number: '',
  status: 'Active',
  repair_email: '',
  sales_email: '',
  cc_emails: '',
  expected_reply_days: '',
};

function toForm(vendor: Vendor) {
  return {
    name: vendor.name,
    contact_person: vendor.contact_person || '',
    email: vendor.email || '',
    phone: vendor.phone || '',
    address: vendor.address || '',
    gst_number: vendor.gst_number || '',
    status: vendor.status,
    repair_email: vendor.repair_email || '',
    sales_email: vendor.sales_email || '',
    cc_emails: vendor.cc_emails || '',
    expected_reply_days: vendor.expected_reply_days != null ? String(vendor.expected_reply_days) : '',
  };
}

export default function Vendors() {
  const { canWrite } = useAuth();
  const { notify } = useNotice();
  const canEdit = canWrite('vendors');
  const [items, setItems] = useState<Vendor[]>([]);
  const [q, setQ] = useState('');
  const [showForm, setShowForm] = useState(false);
  const [editingId, setEditingId] = useState<number | null>(null);
  const [form, setForm] = useState(emptyForm);
  const [error, setError] = useState('');
  const [pendingDelete, setPendingDelete] = useState<Vendor | null>(null);
  const [blockDialog, setBlockDialog] = useState<
    { type: 'delete-active' | 'delete-supplied'; vendor: Vendor } | null
  >(null);
  const [deleting, setDeleting] = useState(false);
  const [composing, setComposing] = useState(false);

  async function load() {
    setItems(await api<Vendor[]>('/api/vendors'));
    setError('');
  }

  useEffect(() => {
    void load().catch((e) => setError(e.message));
  }, []);

  useSilentRefresh(() => load().catch(() => undefined));

  const visible = useMemo(
    () =>
      items.filter((vendor) =>
        matchesSearch(q, [
          vendor.vendor_code,
          vendor.name,
          vendor.contact_person,
          vendor.phone,
          vendor.status,
        ]),
      ),
    [items, q],
  );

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

  function startEdit(vendor: Vendor) {
    setError('');
    setEditingId(vendor.id);
    setForm(toForm(vendor));
    setShowForm(true);
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setError('');
    const payload = {
      ...form,
      email: form.email || null,
      repair_email: form.repair_email.trim() || null,
      sales_email: form.sales_email.trim() || null,
      cc_emails: form.cc_emails.trim() || null,
      expected_reply_days: form.expected_reply_days ? Number(form.expected_reply_days) : null,
    };
    const label = form.name.trim();
    const wasEditing = Boolean(editingId);
    try {
      if (editingId) {
        await api(`/api/vendors/${editingId}`, {
          method: 'PUT',
          body: JSON.stringify(payload),
        });
      } else {
        await api('/api/vendors', {
          method: 'POST',
          body: JSON.stringify(payload),
        });
      }
      closeForm();
      await load();
      notify(
        wasEditing ? `Changes to ${label} saved.` : `${label} is now on the vendor register.`,
        wasEditing ? 'Vendor updated' : 'Vendor registered',
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed');
    }
  }

  function requestDelete(vendor: Vendor) {
    setError('');
    if (vendor.status === 'Active') {
      setBlockDialog({ type: 'delete-active', vendor });
      return;
    }
    if (vendor.has_supplied_assets) {
      setBlockDialog({ type: 'delete-supplied', vendor });
      return;
    }
    setPendingDelete(vendor);
  }

  async function confirmDelete() {
    if (!pendingDelete || pendingDelete.status === 'Active' || pendingDelete.has_supplied_assets) {
      return;
    }
    setDeleting(true);
    setError('');
    try {
      await api(`/api/vendors/${pendingDelete.id}`, { method: 'DELETE' });
      if (editingId === pendingDelete.id) closeForm();
      const removed = pendingDelete.name;
      setPendingDelete(null);
      await load();
      notify(`${removed} was removed from the vendor register.`, 'Vendor removed');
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
        title="Vendors"
        subtitle="Where assets came from"
        actions={
          canEdit ? (
            <>
              <button type="button" className="btn" onClick={() => setComposing(true)}>
                Email vendors
              </button>
              <button type="button" className="btn primary" onClick={startCreate}>
                {showForm && editingId === null ? 'Cancel' : 'Add vendor'}
              </button>
            </>
          ) : undefined
        }
      />
      {composing ? <PurchaseEmailDialog vendors={items} onClose={() => setComposing(false)} /> : null}
      {error && !showForm ? <div className="alert error">{error}</div> : null}

      {showForm ? (
        <div className="modal-backdrop" onClick={closeForm}>
          <div
            className="modal form-modal"
            role="dialog"
            aria-modal="true"
            aria-labelledby="vendor-form-title"
            onClick={(e) => e.stopPropagation()}
          >
            <h3 id="vendor-form-title">{editingId ? 'Edit vendor' : 'Add vendor'}</h3>
            {error ? <div className="alert error">{error}</div> : null}
            <form className="form-grid" onSubmit={onSubmit}>
              {(
                [
                  ['name', 'Name'],
                  ['contact_person', 'Contact person'],
                  ['email', 'Email'],
                  ['phone', 'Phone'],
                  ['address', 'Address'],
                  ['gst_number', 'GST number'],
                  ['repair_email', 'Repair email'],
                  ['sales_email', 'Sales email'],
                  ['cc_emails', 'CC on every email (comma-separated)'],
                ] as const
              ).map(([field, label]) => (
                <label key={field}>
                  {label}
                  <input
                    required={field === 'name'}
                    value={form[field]}
                    onChange={(e) => setForm({ ...form, [field]: e.target.value })}
                  />
                </label>
              ))}
              <label>
                Reply expected within (days)
                <input
                  type="number"
                  min={1}
                  max={60}
                  value={form.expected_reply_days}
                  placeholder="2"
                  onChange={(e) => setForm({ ...form, expected_reply_days: e.target.value })}
                />
              </label>
              <label>
                Status
                <select value={form.status} onChange={(e) => setForm({ ...form, status: e.target.value })}>
                  <option>Active</option>
                  <option>Inactive</option>
                </select>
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
        placeholder="Search code, name, contact, phone, status"
      />

      <section className="panel">
        <div className="table-scroll">
        <table className="vendors-table">
          <thead>
            <tr>
              <th>Code</th>
              <th>Name</th>
              <th>Contact</th>
              <th>Phone</th>
              <th>Status</th>
              {canEdit ? <th className="col-actions">Actions</th> : null}
            </tr>
          </thead>
          <tbody>
            {visible.length === 0 ? (
              <tr>
                <td colSpan={canEdit ? 6 : 5} className="muted">
                  No vendors found.
                </td>
              </tr>
            ) : (
              visible.map((vendor) => (
                <TableRowLink key={vendor.id} to={`/vendors/${vendor.id}`}>
                  <td>
                    <Link to={`/vendors/${vendor.id}`}>{vendor.vendor_code}</Link>
                  </td>
                  <td>{vendor.name}</td>
                  <td>{vendor.contact_person || '—'}</td>
                  <td>{vendor.phone || '—'}</td>
                  <td>
                    <StatusBadge status={vendor.status} />
                  </td>
                  {canEdit ? (
                    <td className="col-actions">
                      <div className="table-actions">
                        <button
                          type="button"
                          className="icon-btn edit"
                          title="Edit"
                          aria-label={`Edit ${vendor.name}`}
                          onClick={() => startEdit(vendor)}
                        >
                          <IconEdit />
                        </button>
                        <button
                          type="button"
                          className="icon-btn delete"
                          title="Delete"
                          aria-label={`Delete ${vendor.name}`}
                          onClick={() => requestDelete(vendor)}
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
            aria-labelledby="vendor-block-title"
            onClick={(e) => e.stopPropagation()}
          >
            <p className="confirm-kicker">Asset Management</p>
            {blockDialog.type === 'delete-active' ? (
              <>
                <h3 id="vendor-block-title">Cannot delete this vendor</h3>
                <p>
                  {blockDialog.vendor.name} ({blockDialog.vendor.vendor_code}) is still{' '}
                  <strong>Active</strong>. Change their status to Inactive first. Vendors that
                  supplied assets stay on record so purchase history is kept.
                </p>
              </>
            ) : (
              <>
                <h3 id="vendor-block-title">Cannot delete this vendor</h3>
                <p>
                  {blockDialog.vendor.name} ({blockDialog.vendor.vendor_code}) supplied assets that
                  are still in the system. Keep this vendor so you can see what was bought from them.
                  Set them Inactive if you no longer purchase from them.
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
            aria-labelledby="vendor-delete-title"
            onClick={(e) => e.stopPropagation()}
          >
            <p className="confirm-kicker">Asset Management</p>
            <h3 id="vendor-delete-title">Remove vendor</h3>
            <p>
              Remove <strong>{pendingDelete.name}</strong> ({pendingDelete.vendor_code}) from Asset
              Management? Use this only when they never supplied assets and are no longer needed.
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
