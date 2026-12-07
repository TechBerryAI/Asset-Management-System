import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { api } from '../../api/client';
import type { User } from '../../types';
import AccountsPanel from './AccountsPanel';

vi.mock('../../api/client', () => ({
  api: vi.fn(),
}));

const me: User = {
  id: 1,
  email: 'admin@test.com',
  full_name: 'Admin One',
  role: 'Admin',
  is_active: true,
  permissions: {},
};

vi.mock('../../auth/AuthContext', () => ({
  useAuth: () => ({ user: me, refresh: vi.fn().mockResolvedValue(undefined) }),
}));

const asha: User = {
  id: 2,
  email: 'asha@test.com',
  full_name: 'Asha Rao',
  role: 'User',
  is_active: true,
  permissions: { assets: 'read' },
};

const mockedApi = vi.mocked(api);

describe('AccountsPanel confirmations', () => {
  let confirmSpy: ReturnType<typeof vi.spyOn>;

  beforeEach(() => {
    mockedApi.mockReset();
    mockedApi.mockImplementation((path: string) => {
      if (path === '/api/users') return Promise.resolve([me, asha]);
      return Promise.resolve(undefined);
    });
    confirmSpy = vi.spyOn(window, 'confirm');
  });

  afterEach(() => {
    expect(confirmSpy).not.toHaveBeenCalled();
    confirmSpy.mockRestore();
  });

  it('asks in an app dialog before deleting an account', async () => {
    const user = userEvent.setup();
    render(<AccountsPanel />);

    await user.click(await screen.findByRole('button', { name: 'Delete Asha Rao' }));
    const dialog = screen.getByRole('dialog', { name: 'Delete account' });
    expect(dialog).toHaveTextContent('asha@test.com');

    await user.click(within(dialog).getByRole('button', { name: 'Delete account' }));
    await waitFor(() => expect(mockedApi).toHaveBeenCalledWith('/api/users/2', { method: 'DELETE' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
  });

  it('deletes nothing when the dialog is cancelled', async () => {
    const user = userEvent.setup();
    render(<AccountsPanel />);

    await user.click(await screen.findByRole('button', { name: 'Delete Asha Rao' }));
    await user.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Cancel' }));

    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(mockedApi).not.toHaveBeenCalledWith('/api/users/2', { method: 'DELETE' });
  });

  it('confirms in an app dialog before making someone an Admin', async () => {
    const user = userEvent.setup();
    render(<AccountsPanel />);

    await user.click(await screen.findByRole('button', { name: 'Edit Asha Rao' }));
    await user.selectOptions(screen.getByRole('combobox', { name: 'Role' }), 'Admin');
    await user.click(screen.getByRole('button', { name: 'Save' }));

    const dialog = screen.getByRole('dialog', { name: 'Make this account an Admin?' });
    expect(dialog).toHaveTextContent('Asha Rao');
    expect(mockedApi).not.toHaveBeenCalledWith('/api/users/2', expect.anything());

    await user.click(within(dialog).getByRole('button', { name: 'Make Admin' }));
    await waitFor(() =>
      expect(mockedApi).toHaveBeenCalledWith('/api/users/2', {
        method: 'PUT',
        body: JSON.stringify({ is_active: true, role: 'Admin', department: null, designation: null }),
      }),
    );
  });

  it('has no quick-set buttons; a department fills in its access', async () => {
    const user = userEvent.setup();
    render(<AccountsPanel />);

    await user.click(await screen.findByRole('button', { name: 'Add account' }));
    expect(screen.queryByText('Quick set:')).not.toBeInTheDocument();
    expect(screen.getByRole('option', { name: 'Accounts' })).toBeInTheDocument();
    expect(screen.getByRole('option', { name: 'HR' })).toBeInTheDocument();
    expect(screen.getByRole('option', { name: 'Operations' })).toBeInTheDocument();

    await user.selectOptions(screen.getByRole('combobox', { name: 'Department' }), 'Accounts');
    const row = screen.getByRole('cell', { name: /^AI spend/ }).closest('tr') as HTMLElement;
    expect(within(row).getByRole('combobox')).toHaveValue('read');
    const invoices = screen.getByRole('cell', { name: /^Invoice import/ }).closest('tr') as HTMLElement;
    expect(within(invoices).getByRole('combobox')).toHaveValue('write');
  });

  it('keeps an Admin from changing their own role, status or department', async () => {
    const user = userEvent.setup();
    render(<AccountsPanel />);

    await user.click(await screen.findByRole('button', { name: 'Edit Admin One' }));
    expect(
      screen.getByText('This is your account. Another Admin must change your role, status or department.'),
    ).toBeInTheDocument();
    expect(screen.getByRole('combobox', { name: 'Role' })).toBeDisabled();
    expect(screen.queryByRole('combobox', { name: 'Department' })).not.toBeInTheDocument();

    // Saving sends no changes, so nothing about the Admin's own account can be altered from here.
    await user.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mockedApi).toHaveBeenCalledWith('/api/users/1', { method: 'PUT', body: '{}' }));
  });

  it('still lets an Admin set another Admin\'s department', async () => {
    const user = userEvent.setup();
    const otherAdmin: User = { ...asha, id: 3, full_name: 'Second Admin', email: 'second@test.com', role: 'Admin' };
    mockedApi.mockImplementation((path: string) =>
      path === '/api/users' ? Promise.resolve([me, otherAdmin]) : Promise.resolve(undefined),
    );
    render(<AccountsPanel />);

    await user.click(await screen.findByRole('button', { name: 'Edit Second Admin' }));
    expect(screen.getByRole('combobox', { name: 'Role' })).toBeEnabled();
    expect(
      screen.queryByText('This is your account. Another Admin must change your role, status or department.'),
    ).not.toBeInTheDocument();
  });
});
