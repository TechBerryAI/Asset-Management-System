/**
 * The real route table and guards, with every page replaced by a stub: who lands where,
 * that old addresses redirect, and that no combination of access sends someone round
 * in a redirect loop (React would throw "Maximum update depth exceeded").
 */
import { render, screen } from '@testing-library/react';
import { MemoryRouter, Outlet, useLocation } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import App from './App';
import { MODULES } from './auth/access';
import type { ModuleKey, User } from './types';

const auth = vi.hoisted(() => ({ user: null as unknown }));

vi.mock('./auth/AuthContext', () => ({
  AuthProvider: ({ children }: { children: React.ReactNode }) => <>{children}</>,
  useAuth: () => ({ user: auth.user, loading: false }),
}));

vi.mock('./components/Layout', () => ({
  default: function LayoutStub() {
    const location = useLocation();
    return (
      <div>
        <span data-testid="where">{location.pathname + location.search}</span>
        <Outlet />
      </div>
    );
  },
}));

const { stub } = vi.hoisted(() => ({
  stub: (name: string) => ({ default: () => `page:${name}` }),
}));
vi.mock('./pages/AssetDetail', () => stub('AssetDetail'));
vi.mock('./pages/AssetForm', () => stub('AssetForm'));
vi.mock('./pages/AuditLog', () => stub('AuditLog'));
vi.mock('./pages/AiSpend', () => stub('AiSpend'));
vi.mock('./pages/Approvals', () => stub('Approvals'));
vi.mock('./pages/Tickets', () => stub('Tickets'));
vi.mock('./pages/InvoiceImports', () => stub('InvoiceImports'));
vi.mock('./pages/InvoiceReview', () => stub('InvoiceReview'));
vi.mock('./pages/TicketDetail', () => stub('TicketDetail'));
vi.mock('./pages/ApprovalDetail', () => stub('ApprovalDetail'));
vi.mock('./pages/Assets', () => stub('Assets'));
vi.mock('./pages/Assignments', () => stub('Assignments'));
vi.mock('./pages/Dashboard', () => stub('Dashboard'));
vi.mock('./pages/EmployeeDetail', () => stub('EmployeeDetail'));
vi.mock('./pages/Employees', () => stub('Employees'));
vi.mock('./pages/Login', () => stub('Login'));
vi.mock('./pages/Repairs', () => stub('Repairs'));
vi.mock('./pages/Reports', () => stub('Reports'));
vi.mock('./pages/Returns', () => stub('Returns'));
vi.mock('./pages/Settings', () => stub('Settings'));
vi.mock('./pages/Software', () => stub('Software'));
vi.mock('./pages/SoftwareDetail', () => stub('SoftwareDetail'));
vi.mock('./pages/SoftwareForm', () => stub('SoftwareForm'));
vi.mock('./pages/VendorDetail', () => stub('VendorDetail'));
vi.mock('./pages/Vendors', () => stub('Vendors'));

function person(role: string, permissions: User['permissions'] = {}): User {
  return { id: 1, email: 'qa@example.com', full_name: 'QA', role, is_active: true, permissions };
}

function visit(path: string) {
  render(
    <MemoryRouter initialEntries={[path]}>
      <App />
    </MemoryRouter>,
  );
  return screen.queryByTestId('where')?.textContent ?? null;
}

afterEach(() => {
  auth.user = null;
});

/** The page each module opens on, and the stub that page renders. */
const LANDING: Record<ModuleKey, [string, string]> = {
  dashboard: ['/', 'Dashboard'],
  assets: ['/assets', 'Assets'],
  invoices: ['/assets/invoices', 'InvoiceImports'],
  software: ['/software', 'Software'],
  ai_spend: ['/software/ai-spend', 'AiSpend'],
  assignments: ['/assignments', 'Assignments'],
  returns: ['/returns', 'Returns'],
  repairs: ['/repairs', 'Repairs'],
  tickets: ['/tickets', 'Tickets'],
  employees: ['/employees', 'Employees'],
  vendors: ['/vendors', 'Vendors'],
  approvals: ['/approvals', 'Approvals'],
  reports: ['/reports', 'Reports'],
  audit: ['/audit', 'AuditLog'],
};

/** Every address in the app, old ones included. */
const ADDRESSES = [
  '/', '/assets', '/assets/servers', '/assets/new', '/assets/new?from=invoice', '/assets/invoices', '/assets/invoices/3', '/assets/5',
  '/assets/5/edit', '/software', '/software/ai-spend', '/software/new', '/software/2', '/software/2/edit',
  '/assignments', '/returns', '/repairs', '/tickets', '/tickets/4', '/employees', '/employees/8', '/vendors',
  '/vendors/6', '/approvals', '/approvals/9', '/reports', '/audit', '/settings', '/settings?tab=email',
  '/ai-spend', '/invoices', '/invoices/3', '/no-such-page',
];

describe('routes', () => {
  it('covers every module with a landing page', () => {
    expect(Object.keys(LANDING).sort()).toEqual(MODULES.map((m) => m.key).sort());
  });

  it.each(MODULES.map((m) => m.key))('someone who can read only %s lands on its page', (key) => {
    auth.user = person('User', { [key]: 'read' });
    const [path, page] = LANDING[key];
    expect(visit('/')).toBe(path);
    expect(screen.getByText(`page:${page}`)).toBeInTheDocument();
  });

  it('someone with no module access lands on Settings (their profile)', () => {
    auth.user = person('User');
    expect(visit('/')).toBe('/settings');
    expect(screen.getByText('page:Settings')).toBeInTheDocument();
  });

  it.each([
    ['Admin', person('Admin')],
    ['asset user', person('User', { dashboard: 'read', assets: 'write', assignments: 'write', returns: 'write', repairs: 'write', employees: 'read', vendors: 'read' })],
    ['Accounts (view only)', person('User', { ai_spend: 'read', software: 'read' })],
    ['Marketing (view only)', person('User', { ai_spend: 'read', software: 'read' })],
    ['AI spend only', person('User', { ai_spend: 'read' })],
    ['invoices only', person('User', { invoices: 'write' })],
    ['audit only', person('User', { audit: 'read' })],
    ['nothing', person('User')],
  ])('%s: every address settles on a page, with no redirect loop', (_label, user) => {
    auth.user = user;
    for (const address of ADDRESSES) {
      const where = visit(address);
      expect(where, address).not.toBeNull();
      expect(screen.getAllByText(/^page:/).length, address).toBe(1);
      document.body.innerHTML = '';
    }
  });

  it.each([
    ['/ai-spend', '/software/ai-spend', 'AiSpend'],
    ['/invoices', '/assets/invoices', 'InvoiceImports'],
    ['/invoices/3', '/assets/invoices/3', 'InvoiceReview'],
    ['/no-such-page', '/', 'Dashboard'],
  ])('old address %s goes to %s', (from, to, page) => {
    auth.user = person('Admin');
    expect(visit(from)).toBe(to);
    expect(screen.getByText(`page:${page}`)).toBeInTheDocument();
  });

  it.each([
    ['/software', '/software/ai-spend'],
    ['/assets/new', '/software/ai-spend'],
    ['/audit', '/software/ai-spend'],
    ['/invoices/3', '/software/ai-spend'],
    ['/ai-spend', '/software/ai-spend'],
  ])('AI spend only: %s goes back to %s', (from, to) => {
    auth.user = person('User', { ai_spend: 'read' });
    expect(visit(from)).toBe(to);
  });

  it('an asset user who cannot import invoices is sent away from the invoice pages', () => {
    auth.user = person('User', { dashboard: 'read', assets: 'write' });
    expect(visit('/assets/invoices/3')).toBe('/');
    document.body.innerHTML = '';
    // Add asset itself stays; the page hides the invoice option (AssetForm tests).
    expect(visit('/assets/new?from=invoice')).toBe('/assets/new?from=invoice');
  });

  it('a read-only asset user cannot open the add and edit forms', () => {
    auth.user = person('User', { assets: 'read' });
    expect(visit('/assets/new')).toBe('/assets');
    document.body.innerHTML = '';
    expect(visit('/assets/5/edit')).toBe('/assets');
  });

  it('signed out: every address goes to the sign-in page', () => {
    for (const address of ['/', '/assets', '/settings', '/ai-spend']) {
      visit(address);
      expect(screen.getByText('page:Login'), address).toBeInTheDocument();
      document.body.innerHTML = '';
    }
  });
});
