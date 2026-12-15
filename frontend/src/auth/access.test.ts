import { describe, expect, it } from 'vitest';
import {
  canHandlePhotoEvidence,
  canManagePhotoRules,
  canRead,
  canWrite,
  firstReadablePath,
  isAdmin,
  isItAdmin,
  modulePath,
} from './access';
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

describe('isItAdmin', () => {
  it('is true only for an active member of the IT Admin department', () => {
    expect(isItAdmin(makeUser({ department: 'IT Admin' }))).toBe(true);
    expect(isItAdmin(makeUser({ role: 'Admin', department: 'IT Admin' }))).toBe(true);
  });

  it('is not given by the Admin role or by another department', () => {
    expect(isItAdmin(makeUser({ role: 'Admin' }))).toBe(false);
    expect(isItAdmin(makeUser({ role: 'Admin', department: null }))).toBe(false);
    for (const department of ['Operations', 'Accounts', 'HR'] as const) {
      expect(isItAdmin(makeUser({ department }))).toBe(false);
    }
  });

  it('is false for a switched-off account or a missing user', () => {
    expect(isItAdmin(makeUser({ department: 'IT Admin', is_active: false }))).toBe(false);
    expect(isItAdmin(null)).toBe(false);
    expect(isItAdmin(undefined)).toBe(false);
  });
});

describe('canManagePhotoRules', () => {
  it('is true for the Admin role and for the IT Admin department', () => {
    expect(canManagePhotoRules(makeUser({ role: 'Admin' }))).toBe(true);
    expect(canManagePhotoRules(makeUser({ role: 'Admin', department: null }))).toBe(true);
    expect(canManagePhotoRules(makeUser({ role: 'Admin', department: 'Operations' }))).toBe(true);
    expect(canManagePhotoRules(makeUser({ department: 'IT Admin' }))).toBe(true);
    expect(canManagePhotoRules(makeUser({ role: 'Admin', department: 'IT Admin' }))).toBe(true);
  });

  it('is false for every other account', () => {
    expect(canManagePhotoRules(makeUser({ department: null }))).toBe(false);
    for (const department of ['Operations', 'Accounts', 'HR'] as const) {
      expect(canManagePhotoRules(makeUser({ department }))).toBe(false);
    }
  });

  it('is false for a switched-off account or a missing user', () => {
    expect(canManagePhotoRules(makeUser({ role: 'Admin', is_active: false }))).toBe(false);
    expect(canManagePhotoRules(makeUser({ department: 'IT Admin', is_active: false }))).toBe(false);
    expect(canManagePhotoRules(null)).toBe(false);
    expect(canManagePhotoRules(undefined)).toBe(false);
  });

  it('gives the Admin role photo-evidence privilege even without the IT Admin department', () => {
    const admin = makeUser({ role: 'Admin' });
    expect(canManagePhotoRules(admin)).toBe(true);
    expect(canHandlePhotoEvidence(admin)).toBe(true);
    expect(isItAdmin(admin)).toBe(false);
    const operations = makeUser({ role: 'Admin', department: 'Operations' });
    expect(canManagePhotoRules(operations)).toBe(true);
    expect(canHandlePhotoEvidence(operations)).toBe(true);
    expect(isItAdmin(operations)).toBe(false);
  });
});

describe('canHandlePhotoEvidence', () => {
  it('is true for Admin role and for the IT Admin department', () => {
    expect(canHandlePhotoEvidence(makeUser({ role: 'Admin' }))).toBe(true);
    expect(canHandlePhotoEvidence(makeUser({ department: 'IT Admin' }))).toBe(true);
  });

  it('is false for other departments and inactive accounts', () => {
    expect(canHandlePhotoEvidence(makeUser({ department: 'Operations' }))).toBe(false);
    expect(canHandlePhotoEvidence(makeUser({ role: 'Admin', is_active: false }))).toBe(false);
    expect(canHandlePhotoEvidence(null)).toBe(false);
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
