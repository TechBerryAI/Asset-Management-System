import { useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { api, downloadFile } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import MonthlyBars from '../components/MonthlyBars';
import { monthLabel } from '../chartFormat';
import PageHeader from '../components/PageHeader';
import SoftwareTabs from '../components/SoftwareTabs';
import { formatDisplayDate, formatMoney } from '../format';
import type { AiDepartmentRow, AiRenewalRow, AiSpendSummary, AiToolRow, AiTrendPoint } from '../types';

type Data = {
  summary: AiSpendSummary;
  tools: AiToolRow[];
  departments: AiDepartmentRow[];
  trend: AiTrendPoint[];
  renewals: AiRenewalRow[];
};

function n(value: string | number | null | undefined) {
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : 0;
}

export default function AiSpend() {
  const { canRead } = useAuth();
  const [data, setData] = useState<Data | null>(null);
  const [error, setError] = useState('');
  const [exporting, setExporting] = useState(false);
  const [showTable, setShowTable] = useState(false);

  useEffect(() => {
    Promise.all([
      api<AiSpendSummary>('/api/ai-spend/summary'),
      api<AiToolRow[]>('/api/ai-spend/by-tool'),
      api<AiDepartmentRow[]>('/api/ai-spend/by-department'),
      api<AiTrendPoint[]>('/api/ai-spend/trend'),
      api<AiRenewalRow[]>('/api/ai-spend/renewals'),
    ])
      .then(([summary, tools, departments, trend, renewals]) => {
        setData({ summary, tools, departments, trend, renewals });
        setError('');
      })
      .catch((err) => setError(err instanceof Error ? err.message : 'Could not load AI spend'));
  }, []);

  const primary = data?.summary.totals.find((t) => t.currency === 'INR') ?? data?.summary.totals[0];
  const currency = primary?.currency ?? 'INR';
  const others = data?.summary.totals.filter((t) => t.currency !== currency) ?? [];
  const trendPoints = useMemo(
    () => (data?.trend ?? []).map((p) => ({ month: p.month, value: n(p.monthly_by_currency[currency]) })),
    [data, currency],
  );
  const primaryTools = (data?.tools ?? []).filter((t) => t.currency === currency);
  const toolMax = Math.max(1, ...primaryTools.map((t) => n(t.monthly_cost)));
  const deptRows = (data?.departments ?? []).filter((d) => d.currency === currency);
  const deptMax = Math.max(1, ...deptRows.map((d) => n(d.monthly_cost)));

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

  return (
    <div>
      <PageHeader
        title="AI spend"
        subtitle="AI tool subscriptions from the Software register (category AI). Read-only: IT changes them under Subscriptions."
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
          <div className="stat-grid ai-stats">
            <div className="stat-card hero-stat">
              <span>Monthly AI spend</span>
              <strong>{formatMoney(currency, primary?.monthly ?? 0)}</strong>
            </div>
            <div className="stat-card">
              <span>Yearly AI spend</span>
              <strong>{formatMoney(currency, primary?.annual ?? 0)}</strong>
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
              <strong>{formatMoney(currency, primary?.possible_saving_monthly ?? 0)}</strong>
              <small className="muted">from unused seats</small>
            </div>
            <div className="stat-card">
              <span>Renewals in 30 days</span>
              <strong>{data.summary.renewals_due_30_days}</strong>
            </div>
          </div>
          {others.length ? (
            <div className="alert warning">
              Also billed in other currencies (not converted):{' '}
              {others.map((t) => `${formatMoney(t.currency, t.monthly)} a month`).join(', ')}.
            </div>
          ) : null}
          {primary && primary.unpriced_plans > 0 ? (
            <p className="muted">
              {primary.unpriced_plans} plan(s) have no price recorded and are not in the totals.
            </p>
          ) : null}

          <section className="panel">
            <div className="panel-toolbar">
              <div>
                <h2>Monthly AI spend, last 12 months ({currency})</h2>
                <p className="muted chart-note">From the stored cost history. Hover a month for its amount.</p>
              </div>
              <button type="button" className="btn compact" onClick={() => setShowTable((v) => !v)}>
                {showTable ? 'Show chart' : 'Show as table'}
              </button>
            </div>
            {showTable ? (
              <div className="table-scroll">
                <table className="audit-table">
                  <thead>
                    <tr>
                      <th>Month</th>
                      <th>Monthly spend ({currency})</th>
                    </tr>
                  </thead>
                  <tbody>
                    {trendPoints.map((p) => (
                      <tr key={p.month}>
                        <td>{monthLabel(p.month)}</td>
                        <td>{formatMoney(currency, p.value)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <MonthlyBars
                points={trendPoints}
                format={(v) => formatMoney(currency, v)}
                label={`Monthly AI spend in ${currency} for the last 12 months`}
              />
            )}
          </section>

          <div className="ai-columns">
            <section className="panel">
              <h2>Spend by tool ({currency} a month)</h2>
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
                        <span className="hbar-fill" style={{ width: `${(n(t.monthly_cost) / toolMax) * 100}%` }} />
                      </span>
                      <span className="hbar-value">{formatMoney(t.currency, t.monthly_cost)}</span>
                    </li>
                  ))}
                </ul>
              )}
            </section>
            <section className="panel">
              <h2>Spend by department ({currency} a month)</h2>
              {deptRows.length === 0 ? (
                <p className="muted">Nothing to show yet.</p>
              ) : (
                <ul className="hbar-list">
                  {deptRows.map((d) => (
                    <li key={`${d.department}-${d.currency}`}>
                      <span className="hbar-label">{d.department}</span>
                      <span className="hbar-track">
                        <span className="hbar-fill" style={{ width: `${(n(d.monthly_cost) / deptMax) * 100}%` }} />
                      </span>
                      <span className="hbar-value">{formatMoney(d.currency, d.monthly_cost)}</span>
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
                    <th>Monthly</th>
                    <th>Yearly</th>
                    <th>Possible saving / month</th>
                    <th>Next renewal</th>
                  </tr>
                </thead>
                <tbody>
                  {data.tools.length === 0 ? (
                    <tr>
                      <td colSpan={10} className="muted">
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
                        <td>{n(t.possible_saving_monthly) > 0 ? formatMoney(t.currency, t.possible_saving_monthly) : '—'}</td>
                        <td>{formatDisplayDate(t.next_renewal_date)}</td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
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
                      <th>Cost per period</th>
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
