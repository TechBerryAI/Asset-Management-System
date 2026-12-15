import type { AccessLevel, Department, ModuleKey, User } from '../types';

/**
 * Permission modules in the order the app shows them. A module that lives inside
 * another section says where (`within`), so the access editor matches the screens.
 */
export const MODULES: { key: ModuleKey; label: string; readOnly?: boolean; within?: string }[] = [
  { key: 'dashboard', label: 'Dashboard' },
  { key: 'assets', label: 'Assets' },
  { key: 'invoices', label: 'Invoice import', within: 'Assets → Add asset' },
  { key: 'software', label: 'Software/Application' },
  { key: 'ai_spend', label: 'AI spend', readOnly: true, within: 'Software/Application' },
  { key: 'assignments', label: 'Assignments' },
  { key: 'returns', label: 'Returns' },
  { key: 'repairs', label: 'Repairs' },
  { key: 'tickets', label: 'Asset tickets' },
  { key: 'employees', label: 'Employees' },
  { key: 'vendors', label: 'Vendors' },
  { key: 'approvals', label: 'Approvals' },
  { key: 'reports', label: 'Reports' },
  { key: 'audit', label: 'Audit log', readOnly: true },
];

/** Where each module's main screen is. Most match the module key; these do not. */
const MODULE_PATHS: Partial<Record<ModuleKey, string>> = {
  dashboard: '/',
  ai_spend: '/software/ai-spend',
  invoices: '/assets/invoices',
};

export function modulePath(module: ModuleKey): string {
  return MODULE_PATHS[module] ?? `/${module}`;
}

export const DEPARTMENTS: Department[] = ['Accounts', 'HR', 'Operations', 'IT Admin'];

/**
 * What each department can open by default. Picking a department fills the access table
 * with this; it can still be adjusted. Keep in step with DEPARTMENT_ACCESS in the API.
 */
export const DEPARTMENT_ACCESS: Record<
  Department,
  { summary: string; permissions: Partial<Record<ModuleKey, AccessLevel>> }
> = {
  'IT Admin': {
    summary: 'The IT team: every module. Decides the IT Head approval step.',
    permissions: {
      dashboard: 'write',
      assets: 'write',
      invoices: 'write',
      software: 'write',
      ai_spend: 'read',
      assignments: 'write',
      returns: 'write',
      repairs: 'write',
      tickets: 'write',
      employees: 'write',
      vendors: 'write',
      approvals: 'write',
      reports: 'write',
      audit: 'read',
    },
  },
  Accounts: {
    summary: 'Finance view: spending, invoices, vendors and reports. Decides the Finance approval step.',
    permissions: {
      dashboard: 'read',
      assets: 'read',
      invoices: 'write',
      software: 'read',
      ai_spend: 'read',
      vendors: 'read',
      approvals: 'write',
      reports: 'read',
    },
  },
  HR: {
    summary: 'People view: manages employees and sees who holds which asset.',
    permissions: {
      dashboard: 'read',
      employees: 'write',
      assets: 'read',
      assignments: 'read',
      returns: 'read',
      approvals: 'write',
    },
  },
  Operations: {
    summary: 'Runs assets day to day: stock, assignments, returns, repairs, tickets and vendors.',
    permissions: {
      dashboard: 'read',
      assets: 'write',
      invoices: 'write',
      software: 'write',
      assignments: 'write',
      returns: 'write',
      repairs: 'write',
      tickets: 'write',
      employees: 'read',
      vendors: 'write',
      approvals: 'write',
      reports: 'read',
    },
  },
};

/** Modules that only show information: the server never grants Write on them. */
export function accessOptionsFor(module: ModuleKey) {
  const mod = MODULES.find((m) => m.key === module);
  return mod?.readOnly ? ACCESS_OPTIONS.filter((opt) => opt.value !== 'write') : ACCESS_OPTIONS;
}

export const ACCESS_OPTIONS: { value: AccessLevel | 'none'; label: string }[] = [
  { value: 'none', label: 'None' },
  { value: 'read', label: 'Read' },
  { value: 'write', label: 'Write' },
];

const READ_LEVELS = new Set(['read', 'write', 'both']);
const WRITE_LEVELS = new Set(['write', 'both']);

export function isAdmin(user: User | null | undefined): boolean {
  return user?.role === 'Admin';
}

/** IT Admin department. The server checks this again on every request. */
export function isItAdmin(user: User | null | undefined): boolean {
  return !!user && user.is_active !== false && user.department === 'IT Admin';
}

/**
 * Who may take, view, verify or override photo evidence, and finish a photo-required step.
 * Active Admin-role accounts (full app control) and active IT Admin department members.
 * The server checks this again.
 */
export function canHandlePhotoEvidence(user: User | null | undefined): boolean {
  return !!user && user.is_active !== false && (isAdmin(user) || isItAdmin(user));
}

/**
 * Who may change the photo rules: same people who handle photo evidence.
 * The server checks this again.
 */
export function canManagePhotoRules(user: User | null | undefined): boolean {
  return canHandlePhotoEvidence(user);
}

export function canRead(user: User | null | undefined, module: ModuleKey): boolean {
  if (!user) return false;
  if (isAdmin(user)) return true;
  return READ_LEVELS.has(user.permissions?.[module] ?? '');
}

export function canWrite(user: User | null | undefined, module: ModuleKey): boolean {
  if (!user) return false;
  if (isAdmin(user)) return true;
  return WRITE_LEVELS.has(user.permissions?.[module] ?? '');
}

export function firstReadablePath(user: User | null | undefined): string {
  if (canRead(user, 'dashboard')) return '/';
  const match = MODULES.find((mod) => mod.key !== 'dashboard' && canRead(user, mod.key));
  return match ? modulePath(match.key) : '/settings';
}
