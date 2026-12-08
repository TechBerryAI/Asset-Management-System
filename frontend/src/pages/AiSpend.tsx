import { useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { api, downloadFile } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import MonthlyBars from '../components/MonthlyBars';
import { monthLabel } from '../chartFormat';
import PageHeader from '../components/PageHeader';
import SoftwareTabs from '../components/SoftwareTabs';
import StatusBadge from '../components/StatusBadge';
import { formatDisplayDate, formatMoney, friendlyStatus } from '../format';
import type {
  AiAlert,
  AiDepartmentRow,
  AiNotCountedRow,
  AiOneTimeRow,
  AiRenewalRow,
  AiSpendSummary,
  AiToolRow,
  AiTrendPoint,
  AiUsageRow,
} from '../types';

type Data = {
  summary: AiSpendSummary;
  tools: AiToolRow[];
  departments: AiDepartmentRow[];
  trend: AiTrendPoint[];
  renewals: AiRenewalRow[];
  usage: AiUsageRow[];
  oneTime: AiOneTimeRow[];
  notCounted: AiNotCountedRow[];
  alerts: AiAlert[];
};

type TrendView = 'contracted' | 'usage' | 'oneTime' | 'combined';

// The three measures come first, one at a time. The combined sum is last and named for what it is.
const TREND_VIEWS: { key: TrendView; label: string }[] = [
  { key: 'contracted', label: 'Monthly contracted' },
  { key: 'usage', label: 'Actual usage' },
  { key: 'oneTime', label: 'One-time AI charges' },
  { key: 'combined', label: 'Combined total' },
];

const ALERT_LABELS: Record<string, string> = {
  RENEWAL: 'Renewal',
  NEW_TOOL: 'New tool',
  UNUSED_SEATS: 'Unused seats',
  BUDGET_EXCEEDED: 'Over budget',
  USAGE_MISSING: 'Usage missing',
};

function n(value: string | number | null | undefined) {
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : 0;
}

function optionalMoney(currency: string, value: string | null | undefined) {
  return value == null ? '—' : formatMoney(currency, value);
}

function usageStatus(row: AiUsageRow) {
  if (row.basis === 'ACTUAL') return row.over_budget ? 'Over budget' : 'Recorded';
  if (row.basis === 'BUDGET') return 'Budget only, nothing recorded';
  return 'Nothing recorded';
}

export default function AiSpend() {
  const { canRead, canWrite } = useAuth();
  const [data, setData] = useState<Data | null>(null);
  const [error, setError] = useState('');
  const [exporting, setExporting] = useState(false);
  const [showTable, setShowTable] = useState(false);
  const [trendView, setTrendView] = useState<TrendView>('contracted');

  useEffect(() => {
    Promise.all([
      api<AiSpendSummary>('/api/ai-spend/summary'),
      api<AiToolRow[]>('/api/ai-spend/by-tool'),
      api<AiDepartmentRow[]>('/api/ai-spend/by-department'),
      api<AiTrendPoint[]>('/api/ai-spend/trend'),
      api<AiRenewalRow[]>('/api/ai-spend/renewals'),
      api<AiUsageRow[]>('/api/ai-spend/usage'),
      api<AiOneTimeRow[]>('/api/ai-spend/one-time'),
      api<AiNotCountedRow[]>('/api/ai-spend/not-counted'),
      api<AiAlert[]>('/api/ai-spend/alerts'),
    ])
      .then(([summary, tools, departments, trend, renewals, usage, oneTime, notCounted, alerts]) => {
        setData({ summary, tools, departments, trend, renewals, usage, oneTime, notCounted, alerts });
        setError('');
      })
      .catch((err) => setError(err instanceof Error ? err.message : 'Could not load AI spend'));
  }, []);

  const primary = data?.summary.totals.find((t) => t.currency === 'INR') ?? data?.summary.totals[0];
  const currency = primary?.currency ?? 'INR';
  const others = data?.summary.totals.filter((t) => t.currency !== currency) ?? [];
  const trendPoints = useMemo(
    () =>
      (data?.trend ?? []).map((p) => {
        const contracted = n(p.monthly_by_currency[currency]);
        const usage = n(p.usage_by_currency?.[currency]);
        const oneTime = n(p.one_time_by_currency?.[currency]);
        const value =
          trendView === 'contracted'
            ? contracted
            : trendView === 'usage'
              ? usage
              : trendView === 'oneTime'
                ? oneTime
                : contracted + usage + oneTime;
        return { month: p.month, value, contracted, usage, oneTime };
      }),
    [data, currency, trendView],
  );
  const primaryTools = (data?.tools ?? []).filter((t) => t.currency === currency);
  const toolValue = (t: AiToolRow) => n(t.monthly_cost);
  const toolMax = Math.max(1, ...primaryTools.map(toolValue));
  const deptRows = (data?.departments ?? []).filter((d) => d.currency === currency);
  const deptValue = (d: AiDepartmentRow) => n(d.monthly_cost);
  const deptMax = Math.max(1, ...deptRows.map(deptValue));
  const money = (value: string | number | null | undefined) => formatMoney(currency, value ?? 0);

  async function exportExcel() {
    setExporting(true);
    try {
      await downloadFile('/api/ai-spend/export', 'ai-spend.xlsx');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Export failed');
    } finally {
      setExporting(false);
    }
  }

  function planLink(productId: number, subscriptionId?: number | null) {
    return `/software/${productId}${subscriptionId ? `?subscription=${subscriptionId}` : ''}`;
  }

  return (
    <div>
      <PageHeader
        title="AI spend"
        subtitle="AI tool subscriptions from the Software register (category AI). Read-only here: IT Admin and Operations record tools and monthly usage under Subscriptions."
        actions={
          <button type="button" className="btn" onClick={() => void exportExcel()} disabled={exporting}>
            {exporting ? 'Exporting…' : 'Export to Excel'}
          </button>
        }
      />
      <SoftwareTabs />
      {error ? <div className="alert error">{error}</div> : null}
      {!data && !error ? <p className="muted">Loading…</p> : null}
      {data ? (
        <>
          <section className="panel" aria-label="Needs attention">
            <h2>Needs attention</h2>
            {data.alerts.length === 0 ? (
              <p className="muted">Nothing needs attention right now.</p>
            ) : (
              <ul className="ai-alerts">
                {data.alerts.map((a, i) => (
                  <li key={`${a.kind}-${a.subscription_id ?? a.product_id}-${i}`} className={`ai-alert ${a.severity}`}>
                    <span className="ai-alert-kind">{ALERT_LABELS[a.kind] ?? friendlyStatus(a.kind)}</span>
                    <span className="ai-alert-text">{a.message}</span>
                    {canRead('software') ? (
                      <Link to={planLink(a.product_id, a.subscription_id)} aria-label={`Open ${a.product_name}`}>
                        Open
                      </Link>
                    ) : null}
                  </li>
                ))}
              </ul>
            )}
          </section>

          <div className="stat-grid ai-stats">
            <div className="stat-card hero-stat">
              <span>Monthly contracted</span>
              <strong>{money(primary?.monthly)}</strong>
              <small className="muted">Fixed plans, per month</small>
            </div>
            <div className="stat-card">
              <span>Actual usage this month</span>
              <strong>{money(primary?.usage_this_month)}</strong>
              <small className="muted">
                {n(primary?.usage_budget_not_reported) > 0
                  ? `${money(primary?.usage_budget_not_reported)} budgeted, not reported yet`
                  : `${data.summary.usage_plans} usage plan${data.summary.usage_plans === 1 ? '' : 's'}, as recorded`}
              </small>
            </div>
            <div className="stat-card">
              <span>One-time AI charges this month</span>
              <strong>{money(primary?.one_time_this_month)}</strong>
              <small className="muted">{money(primary?.one_time_this_year)} this year</small>
            </div>
            <div className="stat-card">
              <span>Combined total this month</span>
              <strong>{money(primary?.combined_this_month)}</strong>
              <small className="muted">
                Reference sum, not actual spend: {money(primary?.monthly)} contracted + {money(primary?.usage_this_month)}{' '}
                usage + {money(primary?.one_time_this_month)} one-time
              </small>
            </div>
            <div className="stat-card">
              <span>Yearly contracted</span>
              <strong>{money(primary?.annual)}</strong>
            </div>
            <div className="stat-card">
              <span>Active AI tools</span>
              <strong>{data.summary.active_tools}</strong>
              <small className="muted">{data.summary.tools_added_this_month} added this month</small>
            </div>
            <div className="stat-card">
              <span>Seats used / bought</span>
              <strong>
                {data.summary.seats_used} / {data.summary.seats_bought}
              </strong>
              <small className="muted">{data.summary.unused_seats} unused</small>
            </div>
            <div className="stat-card">
              <span>Possible monthly saving</span>
              <strong>{money(primary?.possible_saving_monthly)}</strong>
              <small className="muted">from unused seats</small>
            </div>
            <div className="stat-card">
              <span>Renewals in 30 days</span>
              <strong>{data.summary.renewals_due_30_days}</strong>
            </div>
          </div>
          {others.length ? (
            <div className="alert warning">
              Also billed in other currencies (not converted), this month:{' '}
              {others
                .map(
                  (t) =>
                    `${formatMoney(t.currency, t.monthly)} contracted, ${formatMoney(t.currency, t.usage_this_month)} actual usage, ${formatMoney(t.currency, t.one_time_this_month)} one-time`,
                )
                .join('; ')}
              .
            </div>
          ) : null}
          {primary && primary.unpriced_plans > 0 ? (
            <p className="muted">
              {primary.unpriced_plans} fixed plan(s) have no price recorded and are not in the totals.
            </p>
          ) : null}
          {data.summary.not_counted_plans > 0 ? (
            <p className="muted">
              {data.summary.not_counted_plans} plan(s) on trial, pending or suspended are not counted until they are
              Active. See &ldquo;Not counted yet&rdquo; below.
            </p>
          ) : null}

          <section className="panel">
            <div className="panel-toolbar">
              <div>
                <h2>Monthly AI cost, last 12 months ({currency})</h2>
                <p className="muted chart-note">
                  One measure at a time. Contracted cost is the month-end figure from the stored cost history; actual
                  usage and one-time AI charges are in the month they belong to. The combined total is only their sum.
                  Hover a month for its amount.
                </p>
              </div>
              <div className="panel-toolbar-actions">
                <div className="segmented" role="group" aria-label="Measure shown">
                  {TREND_VIEWS.map((view) => (
                    <button
                      key={view.key}
                      type="button"
                      className={trendView === view.key ? 'is-active' : ''}
                      aria-pressed={trendView === view.key}
                      onClick={() => setTrendView(view.key)}
                    >
                      {view.label}
                    </button>
                  ))}
                </div>
                <button type="button" className="btn compact" onClick={() => setShowTable((v) => !v)}>
                  {showTable ? 'Show chart' : 'Show as table'}
                </button>
              </div>
            </div>
            {showTable ? (
              <div className="table-scroll">
                <table className="audit-table">
                  <thead>
                    <tr>
                      <th>Month</th>
                      <th>Monthly contracted ({currency})</th>
                      <th>Actual usage ({currency})</th>
                      <th>One-time AI charges ({currency})</th>
                      <th>Combined total ({currency})</th>
                    </tr>
                  </thead>
                  <tbody>
                    {trendPoints.map((p) => (
                      <tr key={p.month}>
                        <td>{monthLabel(p.month)}</td>
                        <td>{formatMoney(currency, p.contracted)}</td>
                        <td>{formatMoney(currency, p.usage)}</td>
                        <td>{formatMoney(currency, p.oneTime)}</td>
                        <td>{formatMoney(currency, p.contracted + p.usage + p.oneTime)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <MonthlyBars
                points={trendPoints}
                format={(v) => formatMoney(currency, v)}
                label={`${TREND_VIEWS.find((v) => v.key === trendView)?.label ?? 'Spend'} in ${currency} for the last 12 months`}
              />
            )}
          </section>

          <div className="ai-columns">
            <section className="panel">
              <h2>Contracted cost by tool ({currency} per month)</h2>
              {primaryTools.length === 0 ? (
                <p className="muted">No AI tools yet. IT sets a product's category to AI in Software.</p>
              ) : (
                <ul className="hbar-list">
                  {primaryTools.map((t) => (
                    <li key={`${t.product_id}-${t.currency}`}>
                      <span className="hbar-label">
                        {canRead('software') ? (
                          <Link to={`/software/${t.product_id}`}>{t.product_name}</Link>
                        ) : (
                          t.product_name
                        )}
                      </span>
                      <span className="hbar-track">
                        <span className="hbar-fill" style={{ width: `${(toolValue(t) / toolMax) * 100}%` }} />
                      </span>
                      <span className="hbar-value">
                        {formatMoney(t.currency, toolValue(t))}
                        {n(t.usage_this_month) > 0 ? (
                          <small className="muted"> · {formatMoney(t.currency, t.usage_this_month)} actual usage</small>
                        ) : null}
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </section>
            <section className="panel">
              <h2>Contracted cost by department ({currency} per month)</h2>
              {deptRows.length === 0 ? (
                <p className="muted">Nothing to show yet.</p>
              ) : (
                <ul className="hbar-list">
                  {deptRows.map((d) => (
                    <li key={`${d.department}-${d.currency}`}>
                      <span className="hbar-label">{d.department}</span>
                      <span className="hbar-track">
                        <span className="hbar-fill" style={{ width: `${(deptValue(d) / deptMax) * 100}%` }} />
                      </span>
                      <span className="hbar-value">
                        {formatMoney(d.currency, deptValue(d))}
                        {n(d.usage_this_month) > 0 ? (
                          <small className="muted"> · {formatMoney(d.currency, d.usage_this_month)} actual usage</small>
                        ) : null}
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </section>
          </div>

          <section className="panel">
            <h2>AI tools</h2>
            <div className="table-scroll">
              <table className="audit-table">
                <thead>
                  <tr>
                    <th>Tool</th>
                    <th>Vendor</th>
                    <th>Department</th>
                    <th>Seats bought</th>
                    <th>Seats used</th>
                    <th>Unused</th>
                    <th>Monthly contracted</th>
                    <th>Yearly contracted</th>
                    <th>Actual usage this month</th>
                    <th>Possible saving / month</th>
                    <th>Next renewal</th>
                  </tr>
                </thead>
                <tbody>
                  {data.tools.length === 0 ? (
                    <tr>
                      <td colSpan={11} className="muted">
                        No AI tools recorded.
                      </td>
                    </tr>
                  ) : (
                    data.tools.map((t) => (
                      <tr key={`${t.product_id}-${t.currency}`}>
                        <td>{t.product_name}</td>
                        <td>{t.vendor_name || '—'}</td>
                        <td>{t.departments.join(', ') || '—'}</td>
                        <td>{t.seats_bought ?? '—'}</td>
                        <td>{t.seats_used}</td>
                        <td>{t.unused_seats ?? '—'}</td>
                        <td>{formatMoney(t.currency, t.monthly_cost)}</td>
                        <td>{formatMoney(t.currency, t.annual_cost)}</td>
                        <td>{n(t.usage_this_month) > 0 ? formatMoney(t.currency, t.usage_this_month) : '—'}</td>
                        <td>{n(t.possible_saving_monthly) > 0 ? formatMoney(t.currency, t.possible_saving_monthly) : '—'}</td>
                        <td>{formatDisplayDate(t.next_renewal_date)}</td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </section>

          <section className="panel" aria-label="Usage and API plans">
            <h2>Usage &amp; API plans</h2>
            <p className="muted chart-note">
              Pay-as-you-go plans have no fixed price. What was billed each month is recorded on the plan under Monthly
              usage by IT Admin or Operations. A budget is shown for comparison and never added to spend.
            </p>
            {data.usage.length === 0 ? (
              <p className="muted">No usage-based AI plans.</p>
            ) : (
              <div className="table-scroll">
                <table className="audit-table">
                  <thead>
                    <tr>
                      <th>Tool</th>
                      <th>Plan</th>
                      <th>Department</th>
                      <th>This month</th>
                      <th>Last month</th>
                      <th>Monthly budget</th>
                      <th>Status</th>
                      {canRead('software') ? <th>Plan</th> : null}
                    </tr>
                  </thead>
                  <tbody>
                    {data.usage.map((u) => (
                      <tr key={u.subscription_id}>
                        <td>{u.product_name}</td>
                        <td>{u.plan_name}</td>
                        <td>{u.department}</td>
                        <td>{optionalMoney(u.currency, u.this_month)}</td>
                        <td>{optionalMoney(u.currency, u.last_month)}</td>
                        <td>{optionalMoney(u.currency, u.budget_monthly)}</td>
                        <td>{usageStatus(u)}</td>
                        {canRead('software') ? (
                          <td>
                            <Link to={planLink(u.product_id, u.subscription_id)} aria-label={`${canWrite('software') ? 'Record usage for' : 'Open'} ${u.product_name} ${u.plan_name}`}>
                              {canWrite('software') ? 'Record usage' : 'Open'}
                            </Link>
                          </td>
                        ) : null}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          <section className="panel" aria-label="One-time AI charges">
            <h2>One-time AI charges</h2>
            <p className="muted chart-note">
              Listed on their own and never added to the monthly contracted figure or to actual usage. The date is the
              plan's start date.
            </p>
            {data.oneTime.length === 0 ? (
              <p className="muted">No one-time or perpetual AI purchases.</p>
            ) : (
              <div className="table-scroll">
                <table className="audit-table">
                  <thead>
                    <tr>
                      <th>Tool</th>
                      <th>Plan</th>
                      <th>Vendor</th>
                      <th>Department</th>
                      <th>Amount</th>
                      <th>Charged on</th>
                      <th>Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.oneTime.map((o) => (
                      <tr key={o.subscription_id}>
                        <td>{o.product_name}</td>
                        <td>{o.plan_name}</td>
                        <td>{o.vendor_name || '—'}</td>
                        <td>{o.department}</td>
                        <td>{optionalMoney(o.currency, o.amount)}</td>
                        <td>{formatDisplayDate(o.charged_on)}</td>
                        <td>
                          <StatusBadge status={o.status} label={friendlyStatus(o.status)} />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          <section className="panel" aria-label="Not counted yet">
            <h2>Not counted yet</h2>
            <p className="muted chart-note">
              Only Active and Renewing plans are in the totals. Trial, pending and suspended plans wait here.
            </p>
            {data.notCounted.length === 0 ? (
              <p className="muted">Every AI plan is either counted or ended.</p>
            ) : (
              <div className="table-scroll">
                <table className="audit-table">
                  <thead>
                    <tr>
                      <th>Tool</th>
                      <th>Plan</th>
                      <th>Department</th>
                      <th>Status</th>
                      <th>Monthly cost</th>
                      <th>Trial ends</th>
                      <th>Why</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.notCounted.map((r) => (
                      <tr key={r.subscription_id}>
                        <td>{r.product_name}</td>
                        <td>{r.plan_name}</td>
                        <td>{r.department}</td>
                        <td>
                          <StatusBadge status={r.status} label={friendlyStatus(r.status)} />
                        </td>
                        <td>{optionalMoney(r.currency, r.monthly_cost)}</td>
                        <td>{formatDisplayDate(r.trial_end_date)}</td>
                        <td>{r.reason}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          <section className="panel">
            <h2>Renewals due in the next 30 days</h2>
            {data.renewals.length === 0 ? (
              <p className="muted">No AI renewals in the next 30 days.</p>
            ) : (
              <div className="table-scroll">
                <table className="audit-table">
                  <thead>
                    <tr>
                      <th>Tool</th>
                      <th>Plan</th>
                      <th>Renewal date</th>
                      <th>Days left</th>
                      <th>Cost per billing cycle</th>
                      <th>Auto renew</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.renewals.map((r) => (
                      <tr key={r.subscription_id}>
                        <td>{r.product_name}</td>
                        <td>{r.plan_name}</td>
                        <td>{formatDisplayDate(r.renewal_date)}</td>
                        <td>{r.days_until_renewal ?? '—'}</td>
                        <td>{formatMoney(r.currency, r.period_cost)}</td>
                        <td>{r.auto_renew ? 'Yes' : 'No'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        </>
      ) : null}
    </div>
  );
}
