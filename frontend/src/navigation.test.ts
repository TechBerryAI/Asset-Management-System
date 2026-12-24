import { describe, expect, it } from 'vitest';
import { NAV_GROUPS, navTarget, visibleNav } from './navigation';
import type { ModuleKey } from './types';

const everything = () => true;
const only = (...modules: ModuleKey[]) => (m: ModuleKey) => modules.includes(m);

function labels(canRead: (m: ModuleKey) => boolean) {
  return visibleNav(canRead).flatMap((g) => g.items.map((i) => i.label));
}

describe('sidebar', () => {
  it('has one entry per area, with features kept inside the area they belong to', () => {
    expect(labels(everything)).toEqual([
      'Dashboard',
      'Assets/Servers',
      'Software/Application',
      'Assignments',
      'Returns',
      'Repairs',
      'Tickets',
      'Employees',
      'Vendors',
      'Approvals',
      'Reports',
      'Audit log',
      'Settings',
    ]);
    const all = NAV_GROUPS.flatMap((g) => g.items.map((i) => i.label));
    for (const moved of ['Invoice import', 'AI spend', 'Email', 'Integrations', 'Photo evidence']) {
      expect(all).not.toContain(moved);
    }
  });

  it('groups entries under section names and leaves out empty groups', () => {
    expect(visibleNav(everything).map((g) => g.label)).toEqual([null, 'Inventory', 'Lifecycle', 'Directory', 'Oversight', null]);
    expect(visibleNav(only('repairs')).map((g) => g.label)).toEqual(['Lifecycle', 'Oversight', null]);
  });

  it('always shows Approvals and Settings, and the Audit log only with audit access', () => {
    expect(labels(only())).toEqual(['Approvals', 'Settings']);
    expect(labels(only('audit'))).toContain('Audit log');
    expect(labels(only('assets'))).not.toContain('Audit log');
  });

  it('sends a view-only AI spend user (Accounts, Marketing) to the AI spend tab of Software', () => {
    const accounts = only('ai_spend');
    expect(labels(accounts)).toEqual(['Software/Application', 'Approvals', 'Settings']);
    const software = visibleNav(accounts).flatMap((g) => g.items).find((i) => i.label === 'Software/Application')!;
    expect(navTarget(software, accounts)).toBe('/software/ai-spend');
    expect(navTarget(software, only('software', 'ai_spend'))).toBe('/software');
  });

  it('sends someone who may only import invoices to Assets → Invoice imports', () => {
    const importer = only('invoices');
    const assets = visibleNav(importer).flatMap((g) => g.items).find((i) => i.label === 'Assets/Servers')!;
    expect(navTarget(assets, importer)).toBe('/assets/invoices');
    expect(navTarget(assets, everything)).toBe('/assets');
  });
});
