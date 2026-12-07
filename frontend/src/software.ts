import type { SoftwareSubscription } from './types';

/** Option lists mirror the values the API accepts (backend/app/models/software.py). */

export const BILLING_CYCLE_LABELS: Record<string, string> = {
  MONTHLY: 'Monthly',
  QUARTERLY: 'Quarterly',
  HALF_YEARLY: 'Half-yearly',
  ANNUAL: 'Annual',
  ONE_TIME: 'One-time',
  USAGE: 'Usage',
  CUSTOM: 'Custom',
};

export const SUBSCRIPTION_STATUS_OPTIONS = [
  'ACTIVE',
  'TRIAL',
  'PENDING',
  'SUSPENDED',
  'EXPIRED',
  'CANCELLED',
  'RENEWING',
] as const;

export const PRODUCT_STATUS_OPTIONS = ['ACTIVE', 'INACTIVE'] as const;

/** Common categories for the product form dropdown. */
export const CATEGORY_OPTIONS = [
  // AI tools show on the AI spend dashboard.
  'AI',
  'Productivity',
  'Collaboration',
  'Security',
  'Cloud infrastructure',
  'Design',
  'Development',
  'Finance',
  'HR',
  'Marketing',
  'Analytics',
  'Customer support',
  'Operations',
  'Other',
] as const;

/**
 * Plain-language name for period_cost: the full amount paid each billing cycle for the
 * whole plan (all seats), not the price of one seat.
 */
export function periodCostLabel(
  billingCycle: string,
  customMonths?: number | string | null,
  licenseModel?: string,
): string {
  if (billingCycle === 'ONE_TIME' || licenseModel === 'PERPETUAL') return 'One-time cost';
  switch (billingCycle) {
    case 'MONTHLY':
      return 'Total cost per month';
    case 'QUARTERLY':
      return 'Total cost per quarter';
    case 'HALF_YEARLY':
      return 'Total cost per 6 months';
    case 'ANNUAL':
      return 'Total cost per year';
    case 'CUSTOM': {
      const months = Number(customMonths);
      return Number.isInteger(months) && months > 0
        ? `Total cost per ${months} month${months === 1 ? '' : 's'}`
        : 'Total cost per billing cycle';
    }
    default:
      return 'Total cost per billing cycle';
  }
}

/** Delivery / packaging type for the product form dropdown. */
export const SOFTWARE_TYPE_OPTIONS = [
  'SaaS',
  'Desktop/Mobile',
  'API / Platform',
  'Plugin / Extension',
  'On-premise',
  'Other',
] as const;

/** Currencies offered in the subscription form. */
export const CURRENCY_OPTIONS = [
  { value: 'INR', label: 'INR — Indian Rupee' },
  { value: 'USD', label: 'USD — US Dollar' },
  { value: 'EUR', label: 'EUR — Euro' },
  { value: 'GBP', label: 'GBP — British Pound' },
  { value: 'AED', label: 'AED — UAE Dirham' },
  { value: 'SGD', label: 'SGD — Singapore Dollar' },
  { value: 'AUD', label: 'AUD — Australian Dollar' },
  { value: 'CAD', label: 'CAD — Canadian Dollar' },
  { value: 'JPY', label: 'JPY — Japanese Yen' },
  { value: 'CHF', label: 'CHF — Swiss Franc' },
] as const;

export const ALLOCATION_TARGET_LABELS: Record<string, string> = {
  EMPLOYEE: 'Employee',
  DEPARTMENT: 'Department',
  ORGANIZATION: 'Organization',
  SERVICE_ACCOUNT: 'Service account',
};

export const ATTACHMENT_KIND_LABELS: Record<string, string> = {
  INVOICE: 'Invoices',
  CONTRACT: 'Contracts',
  PURCHASE_ORDER: 'Purchase orders',
  LICENSE_AGREEMENT: 'License agreements',
};

/** Secondary text next to the effective-status badge. The server decides the state. */
export const RENEWAL_STATE_LABELS: Record<string, string> = {
  AWAITING_CONFIRMATION: 'Awaiting confirmation',
  DUE: 'Due',
  OVERDUE: 'Overdue',
  MISSING: 'Missing renewal date',
  UPCOMING: 'Upcoming',
  NOT_APPLICABLE: 'Not applicable',
};

export function renewalStateLabel(state?: string | null) {
  if (!state) return '';
  return RENEWAL_STATE_LABELS[state] ?? state.replaceAll('_', ' ').toLowerCase().replace(/^\w/, (c) => c.toUpperCase());
}

export function billingCycleLabel(sub: Pick<SoftwareSubscription, 'billing_cycle' | 'custom_cycle_months'>) {
  const base = BILLING_CYCLE_LABELS[sub.billing_cycle] ?? sub.billing_cycle;
  if (sub.billing_cycle === 'CUSTOM' && sub.custom_cycle_months) {
    return `${base} (every ${sub.custom_cycle_months} month${sub.custom_cycle_months === 1 ? '' : 's'})`;
  }
  return base;
}

/** Null seats means unlimited or not seat based; zero is a real quantity. */
export function seatsLabel(seatCount: number | null | undefined) {
  return seatCount == null ? 'Unlimited' : String(seatCount);
}

/** One-time and perpetual purchases do not roll forward, so they cannot be renewed. */
export function isRenewable(sub: Pick<SoftwareSubscription, 'billing_cycle' | 'license_model' | 'stored_status' | 'status'>) {
  if (sub.billing_cycle === 'ONE_TIME' || sub.license_model === 'PERPETUAL') return false;
  const stored = sub.stored_status || sub.status;
  return ['ACTIVE', 'TRIAL', 'PENDING', 'RENEWING', 'EXPIRED'].includes(stored);
}

export function isSeatless(licenseModel: string) {
  return licenseModel === 'USAGE' || licenseModel === 'CONSUMPTION';
}

export function allocationTargetName(a: {
  target_type: string;
  employee_name: string | null;
  department: string | null;
  label: string | null;
}) {
  if (a.target_type === 'EMPLOYEE') return a.employee_name || 'Employee';
  if (a.target_type === 'DEPARTMENT') return a.department || 'Department';
  if (a.target_type === 'ORGANIZATION') return a.label || 'Whole organization';
  return a.label || 'Service account';
}

export const MAX_ATTACHMENT_BYTES = 10 * 1024 * 1024;
export const ALLOWED_ATTACHMENT_TYPES = new Set(['application/pdf', 'image/jpeg', 'image/png', 'image/webp']);
export const ALLOWED_ATTACHMENT_EXT = new Set(['.pdf', '.jpg', '.jpeg', '.png', '.webp']);

export function attachmentProblem(file: File): string | null {
  const ext = file.name.includes('.') ? `.${file.name.split('.').pop()!.toLowerCase()}` : '';
  if (!ALLOWED_ATTACHMENT_EXT.has(ext) || (file.type && !ALLOWED_ATTACHMENT_TYPES.has(file.type))) {
    return `${file.name}: only PDF, JPG, PNG or WEBP files are allowed.`;
  }
  if (file.size > MAX_ATTACHMENT_BYTES) return `${file.name}: files can be at most 10 MB.`;
  if (file.size === 0) return `${file.name}: the file is empty.`;
  return null;
}
