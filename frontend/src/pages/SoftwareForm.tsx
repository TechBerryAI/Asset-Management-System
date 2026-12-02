import { useEffect, useMemo, useState, type FormEvent } from 'react';
import { Link, useLocation, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { api } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import DateField from '../components/DateField';
import PageHeader from '../components/PageHeader';
import SearchableSelect from '../components/SearchableSelect';
import { todayIsoDate } from '../format';
import { useNotice } from '../notice/NoticeContext';
import {
  BILLING_CYCLE_LABELS,
  CATEGORY_OPTIONS,
  CURRENCY_OPTIONS,
  LICENSE_MODEL_LABELS,
  PRODUCT_STATUS_OPTIONS,
  SOFTWARE_TYPE_OPTIONS,
  SUBSCRIPTION_STATUS_OPTIONS,
  isSeatless,
} from '../software';
import type { Employee, SoftwareProduct, SoftwareProductDetail, SoftwareSubscription } from '../types';

type ProductForm = {
  name: string;
  category: string;
  software_type: string;
  description: string;
  website: string;
  product_url: string;
  owner_employee_id: string;
  department: string;
  status: string;
  notes: string;
};

type SubscriptionForm = {
  plan_name: string;
  license_model: string;
  billing_cycle: string;
  custom_cycle_months: string;
  currency: string;
  unit_price: string;
  period_cost: string;
  seat_count: string;
  current_period_spend: string;
  budget_amount: string;
  start_date: string;
  renewal_date: string;
  trial_end_date: string;
  cancellation_effective_date: string;
  auto_renew: boolean;
  status: string;
  contract_reference: string;
  purchase_order_reference: string;
  notes: string;
  cost_owner_department: string;
  onboarded_on: string;
};

const EMPTY_PRODUCT: ProductForm = {
  name: '',
  category: '',
  software_type: '',
  description: '',
  website: '',
  product_url: '',
  owner_employee_id: '',
  department: '',
  status: 'ACTIVE',
  notes: '',
};

function emptySubscription(): SubscriptionForm {
  return {
    plan_name: '',
    license_model: 'PER_USER',
    billing_cycle: 'ANNUAL',
    custom_cycle_months: '',
    currency: 'INR',
    unit_price: '',
    period_cost: '',
    seat_count: '',
    current_period_spend: '',
    budget_amount: '',
    start_date: todayIsoDate(),
    renewal_date: '',
    trial_end_date: '',
    cancellation_effective_date: '',
    auto_renew: false,
    status: 'ACTIVE',
    contract_reference: '',
    purchase_order_reference: '',
    notes: '',
    cost_owner_department: '',
    onboarded_on: '',
  };
}

function text(value: unknown) {
  return value == null ? '' : String(value);
}

function productToForm(p: SoftwareProduct): ProductForm {
  return {
    name: p.name,
    category: text(p.category),
    software_type: text(p.software_type),
    description: text(p.description),
    website: text(p.website),
    product_url: text(p.product_url),
    owner_employee_id: text(p.owner_employee_id),
    department: text(p.department),
    status: p.status,
    notes: text(p.notes),
  };
}

function subscriptionToForm(s: SoftwareSubscription): SubscriptionForm {
  return {
    plan_name: s.plan_name,
    license_model: s.license_model,
    billing_cycle: s.billing_cycle,
    custom_cycle_months: text(s.custom_cycle_months),
    currency: s.currency,
    unit_price: text(s.unit_price),
    period_cost: text(s.period_cost),
    seat_count: text(s.seat_count),
    current_period_spend: text(s.current_period_spend),
    budget_amount: text(s.budget_amount),
    start_date: s.start_date,
    renewal_date: text(s.renewal_date),
    trial_end_date: text(s.trial_end_date),
    cancellation_effective_date: text(s.cancellation_effective_date),
    auto_renew: Boolean(s.auto_renew),
    // The form edits the stored status. The detail page shows the effective one.
    status: s.stored_status || s.status,
    contract_reference: text(s.contract_reference),
    purchase_order_reference: text(s.purchase_order_reference),
    notes: text(s.notes),
    cost_owner_department: text(s.cost_owner_department),
    onboarded_on: text(s.onboarded_on),
  };
}

function orNull(value: string) {
  const trimmed = value.trim();
  return trimmed === '' ? null : trimmed;
}

function intOrNull(value: string) {
  const trimmed = value.trim();
  if (trimmed === '') return null;
  const n = Number(trimmed);
  return Number.isInteger(n) ? n : null;
}

function subscriptionPayload(f: SubscriptionForm) {
  const seatless = isSeatless(f.license_model);
  return {
    plan_name: f.plan_name.trim(),
    license_model: f.license_model,
    billing_cycle: f.billing_cycle,
    custom_cycle_months: f.billing_cycle === 'CUSTOM' ? intOrNull(f.custom_cycle_months) : null,
    currency: f.currency.trim().toUpperCase() || 'INR',
    unit_price: seatless ? null : orNull(f.unit_price),
    period_cost: orNull(f.period_cost),
    seat_count: seatless ? null : intOrNull(f.seat_count),
    current_period_spend: orNull(f.current_period_spend),
    budget_amount: orNull(f.budget_amount),
    start_date: f.start_date,
    renewal_date: orNull(f.renewal_date),
    trial_end_date: f.status === 'TRIAL' ? orNull(f.trial_end_date) : null,
    cancellation_effective_date: orNull(f.cancellation_effective_date),
    auto_renew: f.auto_renew,
    status: f.status,
    contract_reference: orNull(f.contract_reference),
    purchase_order_reference: orNull(f.purchase_order_reference),
    notes: orNull(f.notes),
    cost_owner_department: orNull(f.cost_owner_department),
    onboarded_on: orNull(f.onboarded_on),
  };
}

type Payload = ReturnType<typeof subscriptionPayload>;

function sameValue(a: unknown, b: unknown) {
  if (a === b) return true;
  const na = Number(a);
  const nb = Number(b);
  if (a != null && b != null && a !== '' && b !== '' && Number.isFinite(na) && Number.isFinite(nb)) {
    return na === nb && typeof a !== 'boolean' && typeof b !== 'boolean';
  }
  return false;
}

/** Send only what changed so the server can re-derive prices the way it expects. */
function changedFields(next: Payload, before: Payload) {
  const diff: Record<string, unknown> = {};
  for (const key of Object.keys(next) as (keyof Payload)[]) {
    if (!sameValue(next[key], before[key])) diff[key] = next[key];
  }
  return diff;
}

function optionList(base: readonly string[], current: string) {
  const values = [...base];
  if (current && !values.includes(current)) values.unshift(current);
  return values;
}

export default function SoftwareForm() {
  const { id } = useParams();
  const editingId = id ? Number(id) : null;
  const navigate = useNavigate();
  const location = useLocation();
  const [params] = useSearchParams();
  const { canRead } = useAuth();
  const { notify } = useNotice();

  const [loading, setLoading] = useState(Boolean(editingId));
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(
    (location.state as { saveError?: string } | null)?.saveError ?? '',
  );
  const [existing, setExisting] = useState<SoftwareProductDetail | null>(null);
  const [employees, setEmployees] = useState<Employee[]>([]);
  const [product, setProduct] = useState<ProductForm>(EMPTY_PRODUCT);
  const [sub, setSub] = useState<SubscriptionForm>(emptySubscription);
  const [subBefore, setSubBefore] = useState<Payload | null>(null);
  // none: product only. new: add a subscription. otherwise the id of the subscription being edited.
  const [subChoice, setSubChoice] = useState<string>(editingId ? 'none' : 'new');

  useEffect(() => {
    if (location.state) navigate(`${location.pathname}${location.search}`, { replace: true, state: {} });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    const requests: Promise<unknown>[] = [];
    if (canRead('employees')) {
      requests.push(
        api<Employee[]>('/api/employees').then((rows) => setEmployees(rows.filter((e) => e.status === 'Active'))),
      );
    }
    if (editingId) {
      requests.push(
        api<SoftwareProductDetail>(`/api/software/products/${editingId}`).then((detail) => {
          setExisting(detail);
          setProduct(productToForm(detail));
          const wanted = params.get('subscription');
          if (wanted === 'new') {
            setSubChoice('new');
          } else {
            const match =
              detail.subscriptions.find((s) => String(s.id) === wanted) ??
              detail.subscriptions.find((s) => s.status !== 'ARCHIVED') ??
              detail.subscriptions[0];
            setSubChoice(match ? String(match.id) : 'none');
          }
        }),
      );
    }
    Promise.all(requests)
      .catch((e) => setError(e instanceof Error ? e.message : 'Failed to load'))
      .finally(() => setLoading(false));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [editingId]);

  useEffect(() => {
    if (!editingId || !existing) return;
    if (subChoice === 'new') {
      setSub(emptySubscription());
      setSubBefore(null);
      return;
    }
    const chosen = existing.subscriptions.find((s) => String(s.id) === subChoice);
    if (chosen) {
      const next = subscriptionToForm(chosen);
      setSub(next);
      setSubBefore(subscriptionPayload(next));
    }
  }, [subChoice, existing, editingId]);

  const ownerOptions = useMemo(() => {
    const rows = employees.map((e) => ({ value: String(e.id), label: `${e.name} (${e.employee_code})` }));
    if (existing?.owner_employee_id && !rows.some((r) => r.value === String(existing.owner_employee_id))) {
      rows.push({
        value: String(existing.owner_employee_id),
        label: existing.owner_name || `Employee ${existing.owner_employee_id}`,
      });
    }
    return rows;
  }, [employees, existing]);

  const departmentOptions = useMemo(() => {
    const names = new Set<string>();
    for (const emp of employees) {
      const dept = emp.department?.trim();
      if (dept) names.add(dept);
    }
    if (product.department.trim()) names.add(product.department.trim());
    if (existing?.department?.trim()) names.add(existing.department.trim());
    return [...names].sort((a, b) => a.localeCompare(b));
  }, [employees, product.department, existing]);

  const categoryOptions = useMemo(
    () => optionList(CATEGORY_OPTIONS, product.category.trim()),
    [product.category],
  );
  const typeOptions = useMemo(
    () => optionList(SOFTWARE_TYPE_OPTIONS, product.software_type.trim()),
    [product.software_type],
  );
  const currencyOptions = useMemo(() => {
    const code = productCurrency(sub.currency);
    if (code && !CURRENCY_OPTIONS.some((c) => c.value === code)) {
      return [{ value: code, label: code }, ...CURRENCY_OPTIONS];
    }
    return CURRENCY_OPTIONS;
  }, [sub.currency]);

  const productArchived = existing?.status === 'ARCHIVED';
  const showSubSection = !editingId || subChoice !== 'none';
  const seatless = isSeatless(sub.license_model);
  const recurringCycle = sub.billing_cycle !== 'ONE_TIME' && sub.license_model !== 'PERPETUAL';

  function productPayload() {
    const body: Record<string, unknown> = {
      name: product.name.trim(),
      category: orNull(product.category),
      software_type: orNull(product.software_type),
      description: orNull(product.description),
      website: orNull(product.website),
      product_url: orNull(product.product_url),
      owner_employee_id: product.owner_employee_id ? Number(product.owner_employee_id) : null,
      department: orNull(product.department),
      notes: orNull(product.notes),
    };
    if (!productArchived) body.status = product.status;
    return body;
  }

  function validateSubscription(): string | null {
    if (!sub.plan_name.trim()) return 'Enter a plan name';
    if (!sub.start_date) return 'Enter the start date';
    if (sub.billing_cycle === 'CUSTOM' && intOrNull(sub.custom_cycle_months) == null) {
      return 'Enter the custom cycle length in months';
    }
    if (sub.currency.trim() && !/^[A-Za-z]{3}$/.test(sub.currency.trim())) {
      return 'Select a currency';
    }
    return null;
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setError('');
    if (!product.name.trim()) {
      setError('Enter the product name');
      return;
    }
    if (showSubSection) {
      const problem = validateSubscription();
      if (problem) {
        setError(problem);
        return;
      }
    }
    setSaving(true);
    let productId = editingId;
    try {
      if (editingId) {
        await api(`/api/software/products/${editingId}`, { method: 'PUT', body: JSON.stringify(productPayload()) });
      } else {
        const created = await api<SoftwareProduct>('/api/software/products', {
          method: 'POST',
          body: JSON.stringify(productPayload()),
        });
        productId = created.id;
      }
      if (showSubSection && productId) {
        try {
          const payload = subscriptionPayload(sub);
          if (subChoice === 'new' || !editingId) {
            await api(`/api/software/products/${productId}/subscriptions`, {
              method: 'POST',
              body: JSON.stringify(payload),
            });
          } else if (subBefore) {
            const diff = changedFields(payload, subBefore);
            if (Object.keys(diff).length > 0) {
              await api(`/api/software/subscriptions/${subChoice}`, { method: 'PUT', body: JSON.stringify(diff) });
            }
          }
        } catch (subErr) {
          const message = subErr instanceof Error ? subErr.message : 'Failed to save the subscription';
          const detail = `${message} The product was saved. Fix the subscription below and save again.`;
          if (!editingId) {
            navigate(`/software/${productId}/edit?subscription=new`, { replace: true, state: { saveError: detail } });
            return;
          }
          setError(detail);
          return;
        }
      }
      notify(editingId ? `Changes to ${product.name.trim()} saved.` : `${product.name.trim()} added.`);
      navigate(`/software/${productId}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed');
    } finally {
      setSaving(false);
    }
  }

  if (loading) return <p className="muted">Loading software…</p>;
  if (editingId && !existing) {
    return (
      <div>
        <PageHeader
          title="Edit software"
          actions={
            <Link className="btn" to="/software">
              Back
            </Link>
          }
        />
        <div className="alert error">{error || 'Software not found.'}</div>
      </div>
    );
  }

  const cancelTo = editingId ? `/software/${editingId}` : '/software';
  const statusOptions: string[] = [...SUBSCRIPTION_STATUS_OPTIONS];
  if (sub.status === 'ARCHIVED') statusOptions.push('ARCHIVED');

  return (
    <div className="soft-page">
      <PageHeader
        title={editingId ? `Edit ${existing?.name || 'software'}` : 'Add software'}
        subtitle={
          editingId
            ? 'Update product details and the selected plan'
            : 'Register the product and its subscription, then assign seats from the detail page'
        }
        actions={
          <Link className="btn" to={cancelTo}>
            Cancel
          </Link>
        }
      />
      {error ? <div className="alert error">{error}</div> : null}
      <form className="panel form-grid soft-form" onSubmit={onSubmit}>
        <div className="full soft-form-section">
          <h3>Product</h3>
        </div>
        <label>
          Name
          <input
            required
            value={product.name}
            onChange={(e) => setProduct({ ...product, name: e.target.value })}
            placeholder="e.g. Microsoft 365"
          />
        </label>
        <label>
          Category
          <select value={product.category} onChange={(e) => setProduct({ ...product, category: e.target.value })}>
            <option value="">Select category</option>
            {categoryOptions.map((value) => (
              <option key={value} value={value}>
                {value}
              </option>
            ))}
          </select>
        </label>
        <label>
          Software type
          <select
            value={product.software_type}
            onChange={(e) => setProduct({ ...product, software_type: e.target.value })}
          >
            <option value="">Select type</option>
            {typeOptions.map((value) => (
              <option key={value} value={value}>
                {value}
              </option>
            ))}
          </select>
        </label>
        <label>
          Owner
          <SearchableSelect
            value={product.owner_employee_id}
            placeholder={canRead('employees') || existing?.owner_employee_id ? 'Select owner' : 'No access to employees'}
            options={ownerOptions}
            onChange={(owner_employee_id) => setProduct({ ...product, owner_employee_id })}
          />
        </label>
        <label>
          Department
          <select value={product.department} onChange={(e) => setProduct({ ...product, department: e.target.value })}>
            <option value="">Select department</option>
            {departmentOptions.map((value) => (
              <option key={value} value={value}>
                {value}
              </option>
            ))}
          </select>
        </label>
        {editingId ? (
          <label>
            Product status
            <select
              value={product.status}
              disabled={productArchived}
              onChange={(e) => setProduct({ ...product, status: e.target.value })}
            >
              {productArchived ? <option value="ARCHIVED">Archived</option> : null}
              {PRODUCT_STATUS_OPTIONS.map((value) => (
                <option key={value} value={value}>
                  {value.charAt(0) + value.slice(1).toLowerCase()}
                </option>
              ))}
            </select>
          </label>
        ) : null}

        <div className="full soft-form-section">
          <h3>Subscription</h3>
        </div>
        {editingId ? (
          <label className="full">
            Plan
            <select value={subChoice} onChange={(e) => setSubChoice(e.target.value)}>
              <option value="none">Product only</option>
              {existing?.subscriptions.map((s) => (
                <option key={s.id} value={String(s.id)}>
                  {s.plan_name}
                </option>
              ))}
              {productArchived ? null : <option value="new">Add a new plan</option>}
            </select>
          </label>
        ) : null}

        {showSubSection ? (
          <>
            <label>
              Plan name
              <input
                required
                value={sub.plan_name}
                onChange={(e) => setSub({ ...sub, plan_name: e.target.value })}
                placeholder="e.g. Business Premium"
              />
            </label>
            <label>
              License model
              <select value={sub.license_model} onChange={(e) => setSub({ ...sub, license_model: e.target.value })}>
                {Object.entries(LICENSE_MODEL_LABELS).map(([value, label]) => (
                  <option key={value} value={value}>
                    {label}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Billing cycle
              <select value={sub.billing_cycle} onChange={(e) => setSub({ ...sub, billing_cycle: e.target.value })}>
                {Object.entries(BILLING_CYCLE_LABELS).map(([value, label]) => (
                  <option key={value} value={value}>
                    {label}
                  </option>
                ))}
              </select>
            </label>
            {sub.billing_cycle === 'CUSTOM' ? (
              <label>
                Custom cycle (months)
                <input
                  type="number"
                  min="1"
                  max="1200"
                  step="1"
                  required
                  value={sub.custom_cycle_months}
                  onChange={(e) => setSub({ ...sub, custom_cycle_months: e.target.value })}
                />
              </label>
            ) : null}
            <label>
              Currency
              <select value={sub.currency} onChange={(e) => setSub({ ...sub, currency: e.target.value })}>
                {currencyOptions.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </label>
            {seatless ? null : (
              <label>
                Seat count
                <input
                  type="number"
                  min="0"
                  step="1"
                  placeholder="Empty = unlimited"
                  value={sub.seat_count}
                  onChange={(e) => setSub({ ...sub, seat_count: e.target.value })}
                />
              </label>
            )}
            <label>
              {recurringCycle ? 'Cost per period' : 'One-time cost'}
              <input
                type="number"
                min="0"
                step="0.01"
                value={sub.period_cost}
                onChange={(e) => setSub({ ...sub, period_cost: e.target.value })}
              />
            </label>
            <label>
              Start date
              <DateField required value={sub.start_date} onChange={(start_date) => setSub({ ...sub, start_date })} />
            </label>
            <label>
              Renewal date
              <DateField value={sub.renewal_date} onChange={(renewal_date) => setSub({ ...sub, renewal_date })} />
            </label>
            <label>
              Cost owner department
              <select
                value={sub.cost_owner_department}
                onChange={(e) => setSub({ ...sub, cost_owner_department: e.target.value })}
              >
                <option value="">Same as product ({product.department.trim() || 'none'})</option>
                {optionList(departmentOptions, sub.cost_owner_department.trim()).map((value) => (
                  <option key={value} value={value}>
                    {value}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Onboarded on
              <DateField value={sub.onboarded_on} onChange={(onboarded_on) => setSub({ ...sub, onboarded_on })} />
            </label>
            <label className="checkbox">
              <input
                type="checkbox"
                checked={sub.auto_renew}
                onChange={(e) => setSub({ ...sub, auto_renew: e.target.checked })}
              />
              Renews automatically
            </label>
            {editingId ? (
              <label>
                Status
                <select value={sub.status} onChange={(e) => setSub({ ...sub, status: e.target.value })}>
                  {statusOptions.map((value) => (
                    <option key={value} value={value}>
                      {value.charAt(0) + value.slice(1).toLowerCase()}
                    </option>
                  ))}
                </select>
              </label>
            ) : null}
          </>
        ) : null}

        <div className="form-actions full">
          <Link className="btn" to={cancelTo}>
            Cancel
          </Link>
          <button className="btn primary" disabled={saving}>
            {saving ? 'Saving…' : editingId ? 'Save changes' : 'Add software'}
          </button>
        </div>
      </form>
    </div>
  );
}

function productCurrency(value: string) {
  return value.trim().toUpperCase();
}
