import { useEffect, useMemo, useState, type FormEvent, type ReactNode } from 'react';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { api, downloadFile, fetchAuthorizedBlob, triggerBlobDownload } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import AttachmentDropzone, {
  AttachmentPreview,
  type AttachmentCardItem,
  type PreviewState,
} from '../components/AttachmentDropzone';
import ConfirmDialog from '../components/ConfirmDialog';
import DateField from '../components/DateField';
import ModuleLink from '../components/ModuleLink';
import PageHeader from '../components/PageHeader';
import SearchableSelect from '../components/SearchableSelect';
import SoftwareHealth from '../components/SoftwareHealth';
import SoftwareSnapshot from '../components/SoftwareSnapshot';
import SoftwareUsagePanel from '../components/SoftwareUsagePanel';
import StatusBadge from '../components/StatusBadge';
import { formatDisplayDate, formatDisplayDateTime, formatMoney, friendlyStatus, todayIsoDate } from '../format';
import { useNotice } from '../notice/NoticeContext';
import { useSilentRefresh } from '../refresh/useSilentRefresh';
import {
  ALLOCATION_TARGET_LABELS,
  ATTACHMENT_KIND_LABELS,
  allocationTargetName,
  attachmentProblem,
  billingCycleLabel,
  isRenewable,
  periodCostLabel,
  renewalStateLabel,
  seatsLabel,
} from '../software';
import { isUsagePlan } from '../softwareUsage';
import type {
  Employee,
  SoftwareAllocation,
  SoftwareAttachment,
  SoftwareProductDetail,
  SoftwareSubscriptionDetail,
} from '../types';

type Modal = 'assign' | 'reassign' | 'revoke' | 'renew' | null;

type TargetState = {
  target_type: string;
  employee_id: string;
  department: string;
  label: string;
  quantity: string;
  notes: string;
};

const EMPTY_TARGET: TargetState = {
  target_type: 'EMPLOYEE',
  employee_id: '',
  department: '',
  label: '',
  quantity: '1',
  notes: '',
};

function Fact({ label, children, className }: { label: string; children: ReactNode; className?: string }) {
  return (
    <div className={className}>
      <dt>{label}</dt>
      <dd>{children}</dd>
    </div>
  );
}

function targetBody(t: TargetState): { body?: Record<string, unknown>; problem?: string } {
  const quantity = t.quantity.trim() === '' ? null : Number(t.quantity);
  if (quantity != null && (!Number.isInteger(quantity) || quantity < 1)) {
    return { problem: 'Quantity must be a whole number of at least 1' };
  }
  const notes = t.notes.trim() || null;
  if (t.target_type === 'EMPLOYEE') {
    if (!t.employee_id) return { problem: 'Select an employee' };
    return { body: { target_type: 'EMPLOYEE', employee_id: Number(t.employee_id), notes } };
  }
  if (t.target_type === 'DEPARTMENT') {
    if (!t.department.trim()) return { problem: 'Enter a department' };
    return { body: { target_type: 'DEPARTMENT', department: t.department.trim(), quantity, notes } };
  }
  if (t.target_type === 'SERVICE_ACCOUNT') {
    if (!t.label.trim()) return { problem: 'Enter a service account or environment label' };
    return { body: { target_type: 'SERVICE_ACCOUNT', label: t.label.trim(), quantity, notes } };
  }
  return { body: { target_type: 'ORGANIZATION', label: t.label.trim() || null, quantity, notes } };
}

function TargetFields({
  value,
  onChange,
  employees,
}: {
  value: TargetState;
  onChange: (next: TargetState) => void;
  employees: Employee[];
}) {
  const set = (patch: Partial<TargetState>) => onChange({ ...value, ...patch });
  return (
    <>
      <label>
        Assign to
        <select
          value={value.target_type}
          onChange={(e) => set({ target_type: e.target.value, quantity: e.target.value === 'EMPLOYEE' ? '1' : value.quantity })}
        >
          {Object.entries(ALLOCATION_TARGET_LABELS).map(([key, label]) => (
            <option key={key} value={key}>
              {label}
            </option>
          ))}
        </select>
      </label>
      {value.target_type === 'EMPLOYEE' ? (
        <label>
          Employee
          <SearchableSelect
            value={value.employee_id}
            placeholder={employees.length ? 'Select employee' : 'No employees available'}
            options={employees.map((e) => ({ value: String(e.id), label: `${e.name} (${e.employee_code})` }))}
            onChange={(employee_id) => set({ employee_id })}
          />
        </label>
      ) : null}
      {value.target_type === 'DEPARTMENT' ? (
        <label>
          Department
          <input value={value.department} onChange={(e) => set({ department: e.target.value })} />
        </label>
      ) : null}
      {value.target_type === 'SERVICE_ACCOUNT' || value.target_type === 'ORGANIZATION' ? (
        <label>
          {value.target_type === 'SERVICE_ACCOUNT' ? 'Service account or environment' : 'Label (optional)'}
          <input value={value.label} onChange={(e) => set({ label: e.target.value })} />
        </label>
      ) : null}
      {value.target_type !== 'EMPLOYEE' ? (
        <label>
          Quantity
          <input type="number" min="1" step="1" value={value.quantity} onChange={(e) => set({ quantity: e.target.value })} />
        </label>
      ) : null}
      <label>
        Notes
        <textarea rows={2} value={value.notes} onChange={(e) => set({ notes: e.target.value })} />
      </label>
    </>
  );
}

function pickFirstOpen(sub: SoftwareSubscriptionDetail | undefined) {
  return sub?.allocations.find((a) => a.is_open)?.id ?? null;
}

export default function SoftwareDetail() {
  const { id } = useParams();
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  // A link such as /software/3?subscription=7 opens that plan first.
  const wantedPlan = Number(searchParams.get('subscription')) || null;
  const { canRead, canWrite } = useAuth();
  const { notify } = useNotice();
  const [product, setProduct] = useState<SoftwareProductDetail | null>(null);
  const [employees, setEmployees] = useState<Employee[]>([]);
  const [error, setError] = useState('');
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [modal, setModal] = useState<Modal>(null);
  const [busy, setBusy] = useState(false);
  const [target, setTarget] = useState<TargetState>(EMPTY_TARGET);
  const [allocationId, setAllocationId] = useState('');
  const [revokeNotes, setRevokeNotes] = useState('');
  const [preview, setPreview] = useState<PreviewState | null>(null);
  const [pendingRemoval, setPendingRemoval] = useState<SoftwareAttachment | null>(null);
  const [removingId, setRemovingId] = useState<number | null>(null);
  const [confirm, setConfirm] = useState<'archive' | 'delete' | null>(null);
  const [showAllHistory, setShowAllHistory] = useState(false);
  const [uploadingKind, setUploadingKind] = useState<string | null>(null);

  const canEdit = canWrite('software');

  useEffect(() => {
    setError('');
  }, [modal]);

  async function load() {
    const data = await api<SoftwareProductDetail>(`/api/software/products/${id}`);
    setProduct(data);
    setSelectedId((current) =>
      current != null && data.subscriptions.some((s) => s.id === current)
        ? current
        : (
            data.subscriptions.find((s) => s.id === wantedPlan) ??
            data.subscriptions.find((s) => s.status !== 'ARCHIVED') ??
            data.subscriptions[0]
          )?.id ?? null,
    );
  }

  useEffect(() => {
    setShowAllHistory(false);
    setSelectedId(null);
    const requests: Promise<unknown>[] = [load()];
    if (canRead('employees')) {
      requests.push(
        api<Employee[]>('/api/employees').then((rows) => setEmployees(rows.filter((e) => e.status === 'Active'))),
      );
    }
    Promise.all(requests).catch((e) => setError(e.message));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id]);

  useSilentRefresh(() => {
    if (!id || modal || confirm) return;
    return load()
      .then(() => setError(''))
      .catch(() => undefined);
  });

  const sub = useMemo(
    () => product?.subscriptions.find((s) => s.id === selectedId),
    [product, selectedId],
  );
  const openAllocations = useMemo(() => (sub?.allocations ?? []).filter((a) => a.is_open), [sub]);

  function closePreview() {
    setPreview((current) => {
      if (current) URL.revokeObjectURL(current.url);
      return null;
    });
  }

  async function previewSaved(row: SoftwareAttachment) {
    if (!product) return;
    const blob = await fetchAuthorizedBlob(`/api/software/products/${product.id}/attachments/${row.id}`);
    setPreview((current) => {
      if (current) URL.revokeObjectURL(current.url);
      return { name: row.original_filename, url: URL.createObjectURL(blob), contentType: blob.type || row.content_type };
    });
  }

  async function uploadFiles(kind: string, files: FileList) {
    if (!product) return;
    setError('');
    setUploadingKind(kind);
    try {
      for (const file of Array.from(files)) {
        const problem = attachmentProblem(file);
        if (problem) throw new Error(problem);
        const body = new FormData();
        body.append('kind', kind);
        body.append('file', file);
        await api(`/api/software/products/${product.id}/attachments`, { method: 'POST', body });
      }
      await load();
      notify('Document added.');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Upload failed');
    } finally {
      setUploadingKind(null);
    }
  }

  async function removeAttachment(row: SoftwareAttachment) {
    if (!product) return;
    setRemovingId(row.id);
    setError('');
    try {
      await api(`/api/software/products/${product.id}/attachments/${row.id}`, { method: 'DELETE' });
      await load();
      notify(`${row.original_filename} removed.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to remove file');
    } finally {
      setRemovingId(null);
      setPendingRemoval(null);
    }
  }

  function openModal(next: Exclude<Modal, null>) {
    setTarget(EMPTY_TARGET);
    setRevokeNotes('');
    setAllocationId(String(pickFirstOpen(sub) ?? ''));
    setModal(next);
  }

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError('');
    try {
      await action();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed');
    } finally {
      setBusy(false);
    }
  }

  function submitAssign(e: FormEvent) {
    e.preventDefault();
    if (!sub) return;
    const built = targetBody(target);
    if (built.problem) return setError(built.problem);
    void run(async () => {
      await api(`/api/software/subscriptions/${sub.id}/assign`, { method: 'POST', body: JSON.stringify(built.body) });
      setModal(null);
      await load();
      notify(`${sub.plan_name} assigned.`);
    });
  }

  function submitReassign(e: FormEvent) {
    e.preventDefault();
    if (!sub) return;
    if (!allocationId) return setError('Select the allocation to reassign');
    const built = targetBody(target);
    if (built.problem) return setError(built.problem);
    void run(async () => {
      await api(`/api/software/subscriptions/${sub.id}/reassign`, {
        method: 'POST',
        body: JSON.stringify({ ...built.body, allocation_id: Number(allocationId) }),
      });
      setModal(null);
      await load();
      notify(`${sub.plan_name} reassigned.`);
    });
  }

  function submitRevoke(e: FormEvent) {
    e.preventDefault();
    if (!sub) return;
    if (!allocationId) return setError('Select the allocation to revoke');
    void run(async () => {
      await api(`/api/software/subscriptions/${sub.id}/revoke`, {
        method: 'POST',
        body: JSON.stringify({ allocation_id: Number(allocationId), notes: revokeNotes.trim() || null }),
      });
      setModal(null);
      await load();
      notify(`License on ${sub.plan_name} revoked.`);
    });
  }

  function submitRenew(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!sub) return;
    const fd = new FormData(e.currentTarget);
    const newStart = String(fd.get('new_start_date') || '');
    const newRenewal = String(fd.get('new_renewal_date') || '');
    if (!newStart || !newRenewal) return setError('Enter both the new start date and the new renewal date');
    const body: Record<string, unknown> = { new_start_date: newStart, new_renewal_date: newRenewal };
    const changed = (key: string, current: unknown) => {
      const next = String(fd.get(key) ?? '').trim();
      if (next !== '' && next !== String(current ?? '')) body[key] = key === 'seat_count' ? Number(next) : next;
    };
    changed('plan_name', sub.plan_name);
    changed('unit_price', sub.unit_price);
    changed('period_cost', sub.period_cost);
    changed('seat_count', sub.seat_count);
    changed('contract_reference', sub.contract_reference);
    changed('purchase_order_reference', sub.purchase_order_reference);
    const auto = fd.get('auto_renew') === 'on';
    if (auto !== sub.auto_renew) body.auto_renew = auto;
    void run(async () => {
      await api(`/api/software/subscriptions/${sub.id}/renew`, { method: 'POST', body: JSON.stringify(body) });
      setModal(null);
      await load();
      notify(`${sub.plan_name} renewed.`);
    });
  }

  function archive() {
    if (!product) return;
    void run(async () => {
      await api(`/api/software/products/${product.id}/archive`, { method: 'POST' });
      setConfirm(null);
      await load();
      notify(`${product.name} archived.`);
    }).finally(() => setConfirm(null));
  }

  function remove() {
    if (!product) return;
    void run(async () => {
      await api(`/api/software/products/${product.id}`, { method: 'DELETE' });
      notify(`${product.name} deleted.`);
      navigate('/software');
    }).finally(() => setConfirm(null));
  }

  if (!product && !error) return <p className="muted">Loading…</p>;
  if (!product) return <div className="alert error">{error}</div>;

  const archived = product.status === 'ARCHIVED';
  const subArchived = sub?.stored_status === 'ARCHIVED';
  const hasSeatRoom = sub ? sub.unused_seats == null || sub.unused_seats > 0 : false;
  const canAssign =
    canEdit && !!sub && !archived && !subArchived && sub.stored_status !== 'CANCELLED' && hasSeatRoom;
  const canMove = canEdit && !!sub && !archived && openAllocations.length > 0;
  const canRenew = canEdit && !!sub && !archived && isRenewable(sub);
  const canDelete = canEdit && product.subscriptions.length === 0 && product.history.length === 0;
  const cancelsOn =
    sub?.cancellation_effective_date && sub.effective_status !== 'CANCELLED' ? sub.cancellation_effective_date : null;

  const historyNewestFirst = [...product.history].sort((a, b) =>
    String(b.created_at ?? b.event_date ?? '').localeCompare(String(a.created_at ?? a.event_date ?? '')) || b.id - a.id,
  );
  const extraHistory = Math.max(0, historyNewestFirst.length - 3);
  const visibleHistory = showAllHistory ? historyNewestFirst : historyNewestFirst.slice(0, 3);

  function attachmentItems(kind: string): AttachmentCardItem[] {
    return product!.attachments
      .filter((row) => row.kind === kind)
      .map((row) => ({
        key: String(row.id),
        name: row.original_filename,
        size: row.size_bytes,
        contentType: row.content_type,
        removing: removingId === row.id,
        onView: () => previewSaved(row).catch((err) => setError(err instanceof Error ? err.message : 'View failed')),
        onDownload: () =>
          downloadFile(`/api/software/products/${product!.id}/attachments/${row.id}`, row.original_filename).catch((err) =>
            setError(err instanceof Error ? err.message : 'Download failed'),
          ),
        onRemove: canEdit ? () => setPendingRemoval(row) : undefined,
      }));
  }

  function allocationLabel(a: SoftwareAllocation) {
    return `${allocationTargetName(a)} · ${ALLOCATION_TARGET_LABELS[a.target_type] ?? a.target_type} · qty ${a.quantity}`;
  }

  return (
    <div>
      <PageHeader
        title={product.name}
        subtitle={[product.category, product.software_type, product.version].filter(Boolean).join(' · ') || undefined}
        actions={
          <>
            {canEdit && !archived ? (
              <Link className="btn primary" to={`/software/${product.id}/edit${sub ? `?subscription=${sub.id}` : ''}`}>
                Edit details
              </Link>
            ) : null}
            {canEdit && !archived ? (
              <Link className="btn" to={`/software/${product.id}/edit?subscription=new`}>
                Add subscription
              </Link>
            ) : null}
            {canEdit && !archived ? (
              <button type="button" className="btn" onClick={() => setConfirm('archive')}>
                Archive
              </button>
            ) : null}
            {canDelete ? (
              <button type="button" className="btn danger" onClick={() => setConfirm('delete')}>
                Delete
              </button>
            ) : null}
            <Link className="btn" to="/software">
              Back to software
            </Link>
          </>
        }
      />
      {error && !modal ? <div className="alert error">{error}</div> : null}

      <SoftwareSnapshot product={product} />
      <SoftwareHealth product={product} />

      {product.subscriptions.length > 1 ? (
        <div className="report-tabs soft-plan-tabs" role="tablist" aria-label="Subscriptions">
          {product.subscriptions.map((s) => (
            <button
              key={s.id}
              type="button"
              role="tab"
              aria-selected={s.id === selectedId}
              className={s.id === selectedId ? 'active' : ''}
              onClick={() => setSelectedId(s.id)}
            >
              {s.plan_name}
            </button>
          ))}
        </div>
      ) : null}

      {sub ? (
        <div className="asset-hero panel" aria-label="Subscription status">
          <div>
            <StatusBadge status={sub.effective_status} />
            {sub.renewal_state ? <p className="muted">{renewalStateLabel(sub.renewal_state)}</p> : null}
            {cancelsOn ? <p className="muted">Cancels on {formatDisplayDate(cancelsOn)}</p> : null}
            <p>
              {openAllocations.length === 0
                ? `Not currently assigned · ${sub.plan_name}`
                : `${openAllocations.length} assigned · ${sub.plan_name} · ${
                    seatsLabel(sub.seat_count) === 'Unlimited'
                      ? 'Unlimited seats'
                      : `${sub.open_allocated_quantity} of ${sub.seat_count} seats used`
                  }`}
            </p>
          </div>
          <div className="action-row">
            {canAssign ? (
              <button type="button" className="btn primary" onClick={() => openModal('assign')}>
                Assign
              </button>
            ) : null}
            {canMove ? (
              <button type="button" className="btn" onClick={() => openModal('reassign')}>
                Reassign
              </button>
            ) : null}
            {canMove ? (
              <button type="button" className="btn" onClick={() => openModal('revoke')}>
                Revoke
              </button>
            ) : null}
            {canRenew ? (
              <button type="button" className="btn" onClick={() => openModal('renew')}>
                Renew
              </button>
            ) : null}
          </div>
        </div>
      ) : (
        <section className="panel">
          <h2>Subscription</h2>
          <p className="muted">No subscription has been added to this product yet.</p>
          {canEdit && !archived ? (
            <Link className="btn primary" to={`/software/${product.id}/edit?subscription=new`}>
              Add subscription
            </Link>
          ) : null}
        </section>
      )}

      <section className="panel asset-card">
        <header className="asset-card-head">
          <div>
            <p className="asset-card-kicker">Overview</p>
            <h2>Basic information</h2>
          </div>
        </header>
        <dl className="info-tiles">
          <Fact label="Software version">{product.version || '—'}</Fact>
          <Fact label="Category">{product.category || '—'}</Fact>
          <Fact label="Software type">{product.software_type || '—'}</Fact>
          {/* Owner is no longer set from the form; it shows only for software saved with one earlier. */}
          {product.owner_employee_id && product.owner_name ? (
            <Fact label="Owner">
              <ModuleLink module="employees" to={`/employees/${product.owner_employee_id}`}>
                {product.owner_name}
              </ModuleLink>
            </Fact>
          ) : null}
          <Fact label="Department">{product.department || '—'}</Fact>
          <Fact label="Website">
            {product.website ? (
              <a href={product.website} target="_blank" rel="noopener noreferrer">
                {product.website}
              </a>
            ) : (
              '—'
            )}
          </Fact>
          <Fact label="Product URL">
            {product.product_url ? (
              <a href={product.product_url} target="_blank" rel="noopener noreferrer">
                {product.product_url}
              </a>
            ) : (
              '—'
            )}
          </Fact>
          {product.description ? (
            <Fact label="Description" className="full">
              <span className="fact-notes">{product.description}</span>
            </Fact>
          ) : null}
          {product.notes ? (
            <Fact label="Notes" className="full">
              <span className="fact-notes">{product.notes}</span>
            </Fact>
          ) : null}
        </dl>
      </section>

      {sub ? (
        <>
          <section className="panel asset-card" aria-label="Current term">
            <header className="asset-card-head">
              <div>
                <p className="asset-card-kicker">Subscription</p>
                <h2>Current term</h2>
              </div>
            </header>
            <dl className="info-tiles">
              <Fact label="Plan">{sub.plan_name}</Fact>
              <Fact label="Stored status">{friendlyStatus(sub.stored_status)}</Fact>
              <Fact label="Billing cycle">{billingCycleLabel(sub)}</Fact>
              <Fact label="Seats purchased">{seatsLabel(sub.seat_count)}</Fact>
              <Fact label="Seats allocated">{sub.open_allocated_quantity}</Fact>
              <Fact label="Start date">{formatDisplayDate(sub.start_date)}</Fact>
              <Fact label="Renewal date">{formatDisplayDate(sub.renewal_date)}</Fact>
              {sub.stored_status === 'TRIAL' || sub.trial_end_date ? (
                <Fact label="Trial ends">{formatDisplayDate(sub.trial_end_date)}</Fact>
              ) : null}
              {sub.cancellation_effective_date ? (
                <Fact label="Cancels on">{formatDisplayDate(sub.cancellation_effective_date)}</Fact>
              ) : null}
              <Fact label="Auto-renew">{sub.auto_renew ? 'Yes' : 'No'}</Fact>
              <Fact label="Contract reference">{sub.contract_reference || '—'}</Fact>
              <Fact label="Purchase order">{sub.purchase_order_reference || '—'}</Fact>
              {sub.notes ? (
                <Fact label="Notes" className="full">
                  <span className="fact-notes">{sub.notes}</span>
                </Fact>
              ) : null}
            </dl>
          </section>

          <section className="panel" aria-label="Previous terms">
            <div className="panel-toolbar">
              <h2>Previous terms</h2>
              {sub.renewal_terms.length > 0 ? (
                <span className="muted">
                  {sub.renewal_terms.length} renewal{sub.renewal_terms.length === 1 ? '' : 's'}
                </span>
              ) : null}
            </div>
            {sub.renewal_terms.length === 0 ? (
              <p className="muted">No previous terms. This subscription has not been renewed yet.</p>
            ) : (
              <div className="table-scroll">
                <table>
                  <thead>
                    <tr>
                      <th>Renewed</th>
                      <th>Previous term</th>
                      <th>Previous cost</th>
                      <th>New term</th>
                      <th>New cost</th>
                      <th>By</th>
                    </tr>
                  </thead>
                  <tbody>
                    {sub.renewal_terms.map((term) => (
                      <tr key={term.id}>
                        <td>{formatDisplayDateTime(term.renewed_at)}</td>
                        <td>
                          {term.previous_plan_name}
                          <div className="asset-secondary">
                            {formatDisplayDate(term.previous_start_date)} – {formatDisplayDate(term.previous_renewal_date)}
                          </div>
                        </td>
                        <td>{formatMoney(term.currency, term.previous_period_cost)}</td>
                        <td>
                          {term.new_plan_name}
                          <div className="asset-secondary">
                            {formatDisplayDate(term.new_start_date)} – {formatDisplayDate(term.new_renewal_date)}
                          </div>
                        </td>
                        <td>{formatMoney(term.currency, term.new_period_cost)}</td>
                        <td>{term.performed_by || term.actor_email || '—'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          <section className="panel" aria-label="Allocations">
            <div className="panel-toolbar">
              <h2>Allocations</h2>
              <span className="muted">
                {openAllocations.length} open · {sub.allocations.length - openAllocations.length} revoked
              </span>
            </div>
            {sub.allocations.length === 0 ? (
              <p className="muted">Nothing is allocated on this subscription.</p>
            ) : (
              <div className="table-scroll">
                <table>
                  <thead>
                    <tr>
                      <th>Allocated to</th>
                      <th>Type</th>
                      <th>Quantity</th>
                      <th>Allocated</th>
                      <th>Revoked</th>
                      <th>Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {sub.allocations.map((a) => (
                      <tr key={a.id}>
                        <td>
                          {a.employee_id ? (
                            <ModuleLink module="employees" to={`/employees/${a.employee_id}`}>
                              {allocationTargetName(a)}
                            </ModuleLink>
                          ) : (
                            allocationTargetName(a)
                          )}
                          {a.notes ? <div className="asset-secondary">{a.notes}</div> : null}
                        </td>
                        <td>{ALLOCATION_TARGET_LABELS[a.target_type] ?? a.target_type}</td>
                        <td>{a.quantity}</td>
                        <td>{formatDisplayDateTime(a.allocated_at)}</td>
                        <td>{a.revoked_at ? formatDisplayDateTime(a.revoked_at) : '—'}</td>
                        <td>{a.is_open ? <StatusBadge status="ACTIVE" label="Open" /> : <StatusBadge status="NONE" label="Revoked" />}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          <section className="panel asset-card" aria-label="Cost">
            <header className="asset-card-head">
              <div>
                <p className="asset-card-kicker">Cost</p>
                <h2>Cost</h2>
              </div>
            </header>
            <p className="muted">All amounts are in {sub.currency}. Figures are calculated by the server.</p>
            <dl className="snapshot-grid">
              <Fact label={`${periodCostLabel(sub.billing_cycle, sub.custom_cycle_months, sub.license_model)} (committed)`}>
                {formatMoney(sub.currency, sub.committed_period_cost ?? sub.period_cost)}
              </Fact>
              <Fact label="Monthly recurring">{formatMoney(sub.currency, sub.monthly_recurring)}</Fact>
              <Fact label="Annual recurring">{formatMoney(sub.currency, sub.annualized_recurring)}</Fact>
              <Fact label="One-time">{formatMoney(sub.currency, sub.one_time_expenditure)}</Fact>
              <Fact label="Cost per seat">{formatMoney(sub.currency, sub.cost_per_seat_per_period)}</Fact>
              <Fact label="Unused seats">{sub.unused_seats == null ? 'Unlimited' : sub.unused_seats}</Fact>
              <Fact label="Unused monthly">{formatMoney(sub.currency, sub.unused_monthly_cost)}</Fact>
              <Fact label="Actual usage">
                {sub.spend_basis === 'ACTUAL' ? formatMoney(sub.currency, sub.actual_usage_spend) : 'Not reported'}
                {sub.spend_basis === 'ACTUAL' ? <span className="snapshot-sub">Spend reported for this period</span> : null}
              </Fact>
              <Fact label="Budget (estimated)">
                {formatMoney(sub.currency, sub.budget_amount ?? sub.estimated_usage_spend)}
                <span className="snapshot-sub">
                  {sub.spend_basis === 'BUDGET'
                    ? 'No actual spend reported, so this estimate is all there is'
                    : 'An estimate, not spend'}
                </span>
              </Fact>
            </dl>

            <h3 className="soft-section-title">Price changes</h3>
            {sub.cost_changes.length === 0 ? (
              <p className="muted">No price changes recorded.</p>
            ) : (
              <div className="table-scroll">
                <table>
                  <thead>
                    <tr>
                      <th>Date</th>
                      <th>Source</th>
                      <th>Cost per billing cycle</th>
                      <th>Seats</th>
                      <th>By</th>
                    </tr>
                  </thead>
                  <tbody>
                    {sub.cost_changes.map((c) => (
                      <tr key={c.id}>
                        <td>{formatDisplayDateTime(c.created_at)}</td>
                        <td>{c.source === 'RENEWAL' ? 'Renewal' : 'Edit'}</td>
                        <td>
                          {formatMoney(c.previous_currency || sub.currency, c.previous_period_cost)} →{' '}
                          {formatMoney(c.new_currency || sub.currency, c.new_period_cost)}
                        </td>
                        <td>
                          {seatsLabel(c.previous_seat_count)} → {seatsLabel(c.new_seat_count)}
                        </td>
                        <td>{c.actor_email || '—'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          {isUsagePlan(sub) ? (
            <SoftwareUsagePanel
              subscriptionId={sub.id}
              planName={sub.plan_name}
              currency={sub.currency}
              startDate={sub.start_date}
              canEdit={canEdit && sub.status !== 'ARCHIVED'}
              onChanged={() => void load()}
            />
          ) : null}
        </>
      ) : null}

      <section className="panel">
        <div className="panel-toolbar">
          <h2>Software history</h2>
          {product.history.length > 0 ? (
            <span className="muted">
              {product.history.length} event{product.history.length === 1 ? '' : 's'}
            </span>
          ) : null}
        </div>
        {product.history.length === 0 ? (
          <p className="muted">No history recorded yet.</p>
        ) : (
          <>
            <div className={`timeline-scroll${showAllHistory && extraHistory > 0 ? ' is-expanded' : ''}`}>
              <ol className="timeline">
                {visibleHistory.map((h) => (
                  <li key={h.id}>
                    <div className="timeline-body">
                      <div className="timeline-meta">
                        <strong>{h.action.replaceAll('_', ' ')}</strong>
                        <span className="timeline-date">
                          {h.created_at ? formatDisplayDateTime(h.created_at) : formatDisplayDate(h.event_date)}
                        </span>
                      </div>
                      <p>{h.description}</p>
                      {h.performed_by ? (
                        <small className="muted">
                          by {h.performed_by}
                          {h.actor_email ? ` (${h.actor_email})` : ''}
                        </small>
                      ) : null}
                    </div>
                  </li>
                ))}
              </ol>
            </div>
            {extraHistory > 0 ? (
              <button type="button" className="btn compact timeline-more" onClick={() => setShowAllHistory((open) => !open)}>
                {showAllHistory ? 'Show less' : `Show more (${extraHistory} more)`}
              </button>
            ) : null}
          </>
        )}
      </section>

      <section className="panel attachment-section" id="documents">
        <h2>Documents</h2>
        <p className="muted warranty-hint">
          Invoices, contracts, purchase orders and license agreements for this product (PDF, JPG, PNG or WEBP, up to 10 MB).
        </p>
        <div className="attachment-grid">
          {Object.entries(ATTACHMENT_KIND_LABELS).map(([kind, label]) => (
            <AttachmentDropzone
              key={kind}
              title={label}
              description={uploadingKind === kind ? 'Uploading…' : ''}
              emptyText={`No ${label.toLowerCase()} on this product.`}
              items={attachmentItems(kind)}
              onAdd={canEdit && !archived ? (files) => void uploadFiles(kind, files) : undefined}
            />
          ))}
        </div>
      </section>

      {modal && sub ? (
        <div className="modal-backdrop" onClick={() => setModal(null)}>
          <div className="modal" onClick={(e) => e.stopPropagation()}>
            {error ? <div className="alert error">{error}</div> : null}

            {modal === 'assign' ? (
              <form onSubmit={submitAssign}>
                <h3>Assign {sub.plan_name}</h3>
                <p className="muted">
                  {sub.unused_seats == null ? 'Unlimited seats.' : `${sub.unused_seats} seat${sub.unused_seats === 1 ? '' : 's'} free.`}
                </p>
                <TargetFields value={target} onChange={setTarget} employees={employees} />
                <div className="form-actions">
                  <button type="button" className="btn" onClick={() => setModal(null)}>
                    Cancel
                  </button>
                  <button className="btn primary" disabled={busy}>
                    {busy ? 'Saving…' : 'Confirm assign'}
                  </button>
                </div>
              </form>
            ) : null}

            {modal === 'reassign' ? (
              <form onSubmit={submitReassign}>
                <h3>Reassign {sub.plan_name}</h3>
                <label>
                  Current allocation
                  <select value={allocationId} onChange={(e) => setAllocationId(e.target.value)}>
                    {openAllocations.map((a) => (
                      <option key={a.id} value={String(a.id)}>
                        {allocationLabel(a)}
                      </option>
                    ))}
                  </select>
                </label>
                <TargetFields value={target} onChange={setTarget} employees={employees} />
                <div className="form-actions">
                  <button type="button" className="btn" onClick={() => setModal(null)}>
                    Cancel
                  </button>
                  <button className="btn primary" disabled={busy}>
                    {busy ? 'Saving…' : 'Confirm reassign'}
                  </button>
                </div>
              </form>
            ) : null}

            {modal === 'revoke' ? (
              <form onSubmit={submitRevoke}>
                <h3>Revoke license</h3>
                <p className="muted">The seat becomes free again. The allocation stays in the history.</p>
                <label>
                  Allocation
                  <select value={allocationId} onChange={(e) => setAllocationId(e.target.value)}>
                    {openAllocations.map((a) => (
                      <option key={a.id} value={String(a.id)}>
                        {allocationLabel(a)}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  Notes
                  <textarea rows={2} value={revokeNotes} onChange={(e) => setRevokeNotes(e.target.value)} />
                </label>
                <div className="form-actions">
                  <button type="button" className="btn" onClick={() => setModal(null)}>
                    Cancel
                  </button>
                  <button className="btn danger" disabled={busy}>
                    {busy ? 'Saving…' : 'Confirm revoke'}
                  </button>
                </div>
              </form>
            ) : null}

            {modal === 'renew' ? (
              <form onSubmit={submitRenew}>
                <h3>Renew {sub.plan_name}</h3>
                <p className="muted">
                  Enter the dates of the new term. The current term is kept under Previous terms. Leave the price fields as they are to renew at the same price.
                </p>
                <label>
                  New start date
                  <DateField name="new_start_date" defaultValue={sub.renewal_date || todayIsoDate()} required />
                </label>
                <label>
                  New renewal date
                  <DateField name="new_renewal_date" required />
                </label>
                <label>
                  Plan name
                  <input name="plan_name" defaultValue={sub.plan_name} />
                </label>
                {sub.seat_count != null ? (
                  <>
                    <label>
                      Seat count
                      <input name="seat_count" type="number" min="1" step="1" required defaultValue={sub.seat_count} />
                    </label>
                    <label>
                      Price per seat ({sub.currency})
                      <input name="unit_price" type="number" min="0" step="0.01" defaultValue={sub.unit_price ?? ''} />
                    </label>
                  </>
                ) : null}
                <label>
                  {periodCostLabel(sub.billing_cycle, sub.custom_cycle_months, sub.license_model)} ({sub.currency})
                  <input name="period_cost" type="number" min="0" step="0.01" defaultValue={sub.period_cost ?? ''} />
                </label>
                <label className="checkbox">
                  <input name="auto_renew" type="checkbox" defaultChecked={sub.auto_renew} />
                  Renews automatically
                </label>
                <label>
                  Contract reference
                  <input name="contract_reference" defaultValue={sub.contract_reference ?? ''} />
                </label>
                <label>
                  Purchase order reference
                  <input name="purchase_order_reference" defaultValue={sub.purchase_order_reference ?? ''} />
                </label>
                <div className="form-actions">
                  <button type="button" className="btn" onClick={() => setModal(null)}>
                    Cancel
                  </button>
                  <button className="btn primary" disabled={busy}>
                    {busy ? 'Saving…' : 'Confirm renewal'}
                  </button>
                </div>
              </form>
            ) : null}
          </div>
        </div>
      ) : null}

      {confirm === 'archive' ? (
        <ConfirmDialog
          title="Archive software"
          confirmLabel="Archive"
          busyLabel="Archiving…"
          busy={busy}
          tone="primary"
          onConfirm={archive}
          onCancel={() => setConfirm(null)}
        >
          <p>
            Archive <strong>{product.name}</strong>? Its subscriptions are archived too. Nothing is deleted, and the
            history is kept.
          </p>
        </ConfirmDialog>
      ) : null}

      {confirm === 'delete' ? (
        <ConfirmDialog
          title="Delete software"
          confirmLabel="Delete"
          busyLabel="Deleting…"
          busy={busy}
          onConfirm={remove}
          onCancel={() => setConfirm(null)}
        >
          <p>
            Delete <strong>{product.name}</strong>? It has no subscriptions and no history, so it can be removed as a
            record added by mistake. This cannot be undone.
          </p>
        </ConfirmDialog>
      ) : null}

      {pendingRemoval ? (
        <ConfirmDialog
          title="Remove document"
          confirmLabel="Remove"
          busyLabel="Removing…"
          busy={removingId === pendingRemoval.id}
          onConfirm={() => void removeAttachment(pendingRemoval)}
          onCancel={() => setPendingRemoval(null)}
        >
          <p>
            Remove <strong>{pendingRemoval.original_filename}</strong> from this product?
          </p>
        </ConfirmDialog>
      ) : null}

      <AttachmentPreview
        preview={preview}
        onClose={closePreview}
        onDownload={() => {
          if (!preview) return;
          void fetch(preview.url)
            .then((res) => res.blob())
            .then((blob) => triggerBlobDownload(blob, preview.name));
        }}
      />
    </div>
  );
}
