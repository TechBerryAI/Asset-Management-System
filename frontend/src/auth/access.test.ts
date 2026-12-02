import { describe, expect, it } from 'vitest';
import { canRead, canWrite, firstReadablePath, isAdmin, modulePath } from './access';
import type { User } from '../types';

function makeUser(overrides: Partial<User> = {}): User {
  return {
    id: 1,
    email: 'user@example.com',
    full_name: 'Test User',
    role: 'User',
    is_active: true,
    permissions: {},
    ...overrides,
  };
}

describe('isAdmin', () => {
  it('is true only for the Admin role', () => {
    expect(isAdmin(makeUser({ role: 'Admin' }))).toBe(true);
    expect(isAdmin(makeUser({ role: 'User' }))).toBe(false);
  });

  it('is false for a missing user', () => {
    expect(isAdmin(null)).toBe(false);
    expect(isAdmin(undefined)).toBe(false);
  });
});

describe('canRead / canWrite', () => {
  it('grants an Admin access to every module regardless of permissions', () => {
    const admin = makeUser({ role: 'Admin', permissions: {} });
    expect(canRead(admin, 'assets')).toBe(true);
    expect(canWrite(admin, 'assets')).toBe(true);
  });

  it('denies a logged-out (missing) user everything', () => {
    expect(canRead(null, 'assets')).toBe(false);
    expect(canWrite(null, 'assets')).toBe(false);
  });

  it('denies access to a module with no permission entry', () => {
    const user = makeUser({ permissions: {} });
    expect(canRead(user, 'assets')).toBe(false);
    expect(canWrite(user, 'assets')).toBe(false);
  });

  it('a "read" permission grants read but not write', () => {
    const user = makeUser({ permissions: { assets: 'read' } });
    expect(canRead(user, 'assets')).toBe(true);
    expect(canWrite(user, 'assets')).toBe(false);
  });

  it('a "write" permission grants both read and write', () => {
    const user = makeUser({ permissions: { assets: 'write' } });
    expect(canRead(user, 'assets')).toBe(true);
    expect(canWrite(user, 'assets')).toBe(true);
  });

  it('permissions on one module do not leak into another', () => {
    const user = makeUser({ permissions: { assets: 'write' } });
    expect(canRead(user, 'employees')).toBe(false);
    expect(canWrite(user, 'employees')).toBe(false);
  });
});

describe('firstReadablePath', () => {
  it('sends a user with dashboard access to the dashboard', () => {
    const user = makeUser({ permissions: { dashboard: 'read' } });
    expect(firstReadablePath(user)).toBe('/');
  });

  it('falls back to the first module the user can read when dashboard is unavailable', () => {
    const user = makeUser({ permissions: { vendors: 'read' } });
    expect(firstReadablePath(user)).toBe('/vendors');
  });

  it('falls back to settings when the user cannot read any module', () => {
    const user = makeUser({ permissions: {} });
    expect(firstReadablePath(user)).toBe('/settings');
  });

  it('sends an Admin to the dashboard', () => {
    expect(firstReadablePath(makeUser({ role: 'Admin' }))).toBe('/');
  });

  it('uses the real address of modules that live inside another area', () => {
    expect(firstReadablePath(makeUser({ permissions: { ai_spend: 'read' } }))).toBe('/software/ai-spend');
    expect(firstReadablePath(makeUser({ permissions: { invoices: 'write' } }))).toBe('/assets/invoices');
    expect(firstReadablePath(makeUser({ permissions: { ai_spend: 'read', software: 'read' } }))).toBe('/software');
  });
});

describe('modulePath', () => {
  it('matches the routes the app registers', () => {
    expect(modulePath('dashboard')).toBe('/');
    expect(modulePath('assets')).toBe('/assets');
    expect(modulePath('ai_spend')).toBe('/software/ai-spend');
    expect(modulePath('invoices')).toBe('/assets/invoices');
    expect(modulePath('audit')).toBe('/audit');
  });
});
