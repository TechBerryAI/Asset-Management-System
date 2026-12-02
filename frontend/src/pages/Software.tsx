import { useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { api } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import FilterMenu from '../components/FilterMenu';
import PageHeader from '../components/PageHeader';
import SearchBar from '../components/SearchBar';
import SoftwareTabs from '../components/SoftwareTabs';
import StatusBadge from '../components/StatusBadge';
import TableRowLink from '../components/TableRowLink';
import { IconEdit, IconTrash } from '../components/icons';
import { formatDisplayDate, formatMoney } from '../format';
import { matchesSearch } from '../search';
import { useSilentRefresh } from '../refresh/useSilentRefresh';
import { useNotice } from '../notice/NoticeContext';
import {
  BILLING_CYCLE_LABELS,
  CATEGORY_OPTIONS,
  LICENSE_MODEL_LABELS,
  RENEWAL_STATE_LABELS,
  billingCycleLabel,
  renewalStateLabel,
  seatsLabel,
} from '../software';
import type { SoftwareProductListItem, SoftwareSubscription } from '../types';

const STATUS_FILTER_OPTIONS = [
  'ACTIVE',
  'TRIAL',
  'PENDING',
  'SUSPENDED',
  'EXPIRED',
  'CANCELLED',
  'RENEWING',
  'ARCHIVED',
].map((value) => ({ value, label: value.charAt(0) + value.slice(1).toLowerCase() }));

function primarySubscription(product: SoftwareProductListItem): SoftwareSubscription | null {
  return (
    product.subscriptions.find((s) => s.effective_status !== 'ARCHIVED' && s.stored_status !== 'ARCHIVED') ??
    product.subscriptions[0] ??
    null
  );
}

function productSecondary(product: SoftwareProductListItem) {
  return [product.category, product.software_type].filter(Boolean).join(' · ') || '—';
}

export default function Software() {
  const { canWrite } = useAuth();
  const { notify } = useNotice();
  const canEdit = canWrite('software');
  const [items, setItems] = useState<SoftwareProductListItem[]>([]);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);
  const [q, setQ] = useState('');
  const [status, setStatus] = useState('');
  const [category, setCategory] = useState('');
  const [renewalState, setRenewalState] = useState('');
  const [cycle, setCycle] = useState('');
  const [license, setLicense] = useState('');
  const [pendingDelete, setPendingDelete] = useState<SoftwareProductListItem | null>(null);
  const [deleting, setDeleting] = useState(false);

  async function loadProducts() {
    setItems(await api<SoftwareProductListItem[]>('/api/software/products'));
  }

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError('');
    loadProducts()
      .catch((e) => {
        if (!cancelled) setError(e instanceof Error ? e.message : 'Failed to load software');
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  useSilentRefresh(() =>
    loadProducts()
      .then(() => setError(''))
      .catch(() => undefined),
  );

  const visible = useMemo(
    () =>
      items.filter((product) => {
        const sub = primarySubscription(product);
        if (status) {
          const effective = sub?.effective_status || product.status;
          if (effective !== status && product.status !== status) return false;
        }
        if (category && product.category !== category) return false;
        if (renewalState && sub?.renewal_state !== renewalState) return false;
        if (cycle && sub?.billing_cycle !== cycle) return false;
        if (license && sub?.license_model !== license) return false;
        return matchesSearch(q, [
          product.name,
          product.category,
          product.software_type,
          product.owner_name,
          product.department,
          product.status,
          sub?.plan_name,
          sub?.effective_status,
          sub?.renewal_state ? renewalStateLabel(sub.renewal_state) : '',
        ]);
      }),
    [items, q, status, category, renewalState, cycle, license],
  );

  async function confirmDelete() {
    if (!pendingDelete) return;
    setDeleting(true);
    setError('');
    try {
      await api(`/api/software/products/${pendingDelete.id}`, { method: 'DELETE' });
      const removed = pendingDelete.name;
      setPendingDelete(null);
      await loadProducts();
      notify(`${removed} deleted.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to delete software');
      setPendingDelete(null);
    } finally {
      setDeleting(false);
    }
  }

  return (
    <div>
      <PageHeader
        title="Software/Application"
        subtitle="Search and manage software subscriptions"
        actions={
          canEdit ? (
            <Link className="btn primary" to="/software/new">
              Add software
            </Link>
          ) : undefined
        }
      />
      <SoftwareTabs />
      {error ? <div className="alert error">{error}</div> : null}

      <SearchBar value={q} onChange={setQ} placeholder="Search product, plan, owner, category, status">
        <FilterMenu
          label="Status"
          value={status}
          options={[{ value: '', label: 'All' }, ...STATUS_FILTER_OPTIONS]}
          onChange={setStatus}
        />
        <FilterMenu
          label="Category"
          value={category}
          options={[
            { value: '', label: 'All' },
            ...CATEGORY_OPTIONS.map((value) => ({ value, label: value })),
          ]}
          onChange={setCategory}
        />
        <FilterMenu
          label="Renewal"
          value={renewalState}
          options={[
            { value: '', label: 'All' },
            ...Object.entries(RENEWAL_STATE_LABELS).map(([value, label]) => ({ value, label })),
          ]}
          onChange={setRenewalState}
        />
        <FilterMenu
          label="Billing"
          value={cycle}
          options={[
            { value: '', label: 'All' },
            ...Object.entries(BILLING_CYCLE_LABELS).map(([value, label]) => ({ value, label })),
          ]}
          onChange={setCycle}
        />
        <FilterMenu
          label="License"
          value={license}
          options={[
            { value: '', label: 'All' },
            ...Object.entries(LICENSE_MODEL_LABELS).map(([value, label]) => ({ value, label })),
          ]}
          onChange={setLicense}
        />
      </SearchBar>

      <section className="panel">
        <div className="panel-toolbar">
          <p className="muted page-stats-count">
            {loading
              ? 'Loading software…'
              : `Showing ${visible.length} of ${items.length} product${items.length === 1 ? '' : 's'}`}
          </p>
        </div>
        <div className="table-scroll">
          <table className="assets-table">
            <thead>
              <tr>
                <th>Product</th>
                <th>Plan</th>
                <th>Status</th>
                <th>Seats</th>
                <th>Cost</th>
                <th>Renewal</th>
                <th>Owner</th>
                {canEdit ? <th className="col-actions">Actions</th> : null}
              </tr>
            </thead>
            <tbody>
              {!loading && visible.length === 0 ? (
                <tr>
                  <td colSpan={canEdit ? 8 : 7} className="muted">
                    No software found.
                  </td>
                </tr>
              ) : (
                visible.map((product) => {
                  const sub = primarySubscription(product);
                  const canDelete = product.subscription_count === 0;
                  return (
                    <TableRowLink key={product.id} to={`/software/${product.id}`} module="software">
                      <td>
                        <Link className="asset-primary" to={`/software/${product.id}`}>
                          {product.name}
                        </Link>
                        <div className="asset-secondary">{productSecondary(product)}</div>
                      </td>
                      <td>
                        {sub ? (
                          <>
                            {sub.plan_name}
                            <div className="asset-secondary">{billingCycleLabel(sub)}</div>
                          </>
                        ) : (
                          <span className="muted">No plan yet</span>
                        )}
                      </td>
                      <td>
                        {sub ? (
                          <>
                            <StatusBadge status={sub.effective_status} />
                            {sub.renewal_state && sub.renewal_state !== 'NOT_APPLICABLE' ? (
                              <div className="asset-secondary">{renewalStateLabel(sub.renewal_state)}</div>
                            ) : null}
                          </>
                        ) : (
                          <StatusBadge status={product.status} />
                        )}
                      </td>
                      <td>
                        {sub ? (
                          `${sub.open_allocated_quantity} / ${seatsLabel(sub.seat_count)}`
                        ) : (
                          <span className="muted">—</span>
                        )}
                      </td>
                      <td>
                        {sub ? formatMoney(sub.currency, sub.period_cost) : <span className="muted">—</span>}
                      </td>
                      <td>
                        {sub ? (
                          <>
                            {formatDisplayDate(sub.renewal_date)}
                            {product.subscription_count > 1 ? (
                              <div className="asset-secondary">
                                {product.subscription_count} plans
                              </div>
                            ) : null}
                          </>
                        ) : (
                          <span className="muted">—</span>
                        )}
                      </td>
                      <td>{product.owner_name || '—'}</td>
                      {canEdit ? (
                        <td className="col-actions">
                          <div className="table-actions">
                            {product.status !== 'ARCHIVED' ? (
                              <Link
                                className="icon-btn edit"
                                to={`/software/${product.id}/edit${sub ? `?subscription=${sub.id}` : ''}`}
                                title="Edit details"
                                aria-label={`Edit ${product.name}`}
                              >
                                <IconEdit />
                              </Link>
                            ) : null}
                            <button
                              type="button"
                              className="icon-btn delete"
                              title={
                                canDelete
                                  ? 'Delete'
                                  : 'Open the product and archive it, or remove its subscriptions first.'
                              }
                              aria-label={`Delete ${product.name}`}
                              disabled={!canDelete}
                              onClick={() => setPendingDelete(product)}
                            >
                              <IconTrash />
                            </button>
                          </div>
                        </td>
                      ) : null}
                    </TableRowLink>
                  );
                })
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
            aria-labelledby="software-delete-title"
            onClick={(e) => e.stopPropagation()}
          >
            <p className="confirm-kicker">Asset Management</p>
            <h3 id="software-delete-title">Delete software</h3>
            <p>
              Delete <strong>{pendingDelete.name}</strong>? It has no subscriptions yet, so it can be removed as a
              record added by mistake. This cannot be undone.
            </p>
            <div className="form-actions">
              <button type="button" className="btn" disabled={deleting} onClick={() => setPendingDelete(null)}>
                Cancel
              </button>
              <button type="button" className="btn danger" disabled={deleting} onClick={() => void confirmDelete()}>
                {deleting ? 'Deleting…' : 'Delete'}
              </button>
            </div>
          </div>
        </div>
      ) : null}
    </div>
  );
}
