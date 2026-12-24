import { modulePath } from './auth/access';
import type { ModuleKey } from './types';

export type NavItem = {
  to: string;
  label: string;
  end?: boolean;
  /** Shown when the person can read any of these modules. None: everyone signed in. */
  modules?: ModuleKey[];
  /** Admin-only sidebar entries (Agent Tracking). */
  adminOnly?: boolean;
};

export type NavGroup = { label: string | null; items: NavItem[] };

/**
 * One sidebar entry per area people come to on purpose. A feature that belongs to a
 * task lives inside that task instead of getting its own entry:
 * - invoice import: Assets → Add asset → From an invoice PDF
 * - AI spend: Software → AI spend tab
 * - photo checks: the Return, Repair and Dispose forms
 * - vendor email: Repairs, Vendors and the vendor page
 * - approval, email, integration and photo rules: Settings
 */
export const NAV_GROUPS: NavGroup[] = [
  { label: null, items: [{ to: '/', label: 'Dashboard', end: true, modules: ['dashboard'] }] },
  {
    label: 'Inventory',
    items: [
      { to: '/assets', label: 'Assets/Servers', modules: ['assets', 'invoices'] },
      { to: '/software', label: 'Software/Application', modules: ['software', 'ai_spend'] },
    ],
  },
  {
    label: 'Lifecycle',
    items: [
      { to: '/assignments', label: 'Assignments', modules: ['assignments'] },
      { to: '/returns', label: 'Returns', modules: ['returns'] },
      { to: '/repairs', label: 'Repairs', modules: ['repairs'] },
      { to: '/tickets', label: 'Tickets', modules: ['tickets'] },
    ],
  },
  {
    label: 'Directory',
    items: [
      { to: '/employees', label: 'Employees', modules: ['employees'] },
      { to: '/vendors', label: 'Vendors', modules: ['vendors'] },
    ],
  },
  {
    label: 'Oversight',
    items: [
      // Everyone signed in: requests waiting for them and the ones they raised.
      { to: '/approvals', label: 'Approvals' },
      { to: '/reports', label: 'Reports', modules: ['reports'] },
      { to: '/audit', label: 'Audit log', modules: ['audit'] },
      { to: '/agent-tracking', label: 'Agent Tracking', adminOnly: true },
    ],
  },
  { label: null, items: [{ to: '/settings', label: 'Settings' }] },
];

/** The groups and entries this person may see; empty groups are left out. */
export function visibleNav(
  canRead: (module: ModuleKey) => boolean,
  isAdmin = false,
): NavGroup[] {
  return NAV_GROUPS.map((group) => ({
    ...group,
    items: group.items.filter((item) => {
      if (item.adminOnly) return isAdmin;
      return !item.modules || item.modules.some((m) => canRead(m));
    }),
  })).filter((group) => group.items.length > 0);
}

/**
 * Where a sidebar entry points for this person. Someone who may open only the part of
 * an area that lives on a sub-page (AI spend without Software, invoice import without
 * Assets) goes straight to that part.
 */
export function navTarget(item: NavItem, canRead: (module: ModuleKey) => boolean): string {
  if (item.to === '/software' && !canRead('software') && canRead('ai_spend')) return modulePath('ai_spend');
  if (item.to === '/assets' && !canRead('assets') && canRead('invoices')) return modulePath('invoices');
  return item.to;
}
