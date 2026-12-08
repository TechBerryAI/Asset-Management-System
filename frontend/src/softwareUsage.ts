/** Helpers for usage-based software plans (API, pay as you go). */

/** A plan that is billed by what is used. These plans take monthly usage entries. */
export function isUsagePlan(plan: { billing_cycle: string; license_model: string }) {
  return plan.billing_cycle === 'USAGE' || plan.license_model === 'USAGE' || plan.license_model === 'CONSUMPTION';
}

/** "2026-11" as "November 2026". */
export function monthName(month: string) {
  const [year, m] = month.split('-').map(Number);
  if (!year || !m) return month;
  return new Date(year, m - 1, 1).toLocaleDateString('en-IN', { month: 'long', year: 'numeric' });
}
