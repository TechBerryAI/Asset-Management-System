import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { changePassword } from '../api/client';
import { NoticeProvider } from '../notice/NoticeContext';
import Settings from './Settings';

vi.mock('../api/client', () => ({
  api: vi.fn(),
  changePassword: vi.fn(),
}));

const auth = vi.hoisted(() => ({ isAdmin: false, itAdmin: false }));

vi.mock('../auth/AuthContext', () => ({
  useAuth: () => ({
    user: {
      id: 2,
      email: 'asha@test.com',
      full_name: 'Asha Rao',
      role: auth.isAdmin ? 'Admin' : 'User',
      is_active: true,
      permissions: {},
    },
    isAdmin: auth.isAdmin,
  }),
}));

// The configuration panels load their own data; here only the tab that shows them matters.
vi.mock('../components/settings/WorkspacePanel', () => ({
  default: ({ section }: { section: string }) => <div data-testid="workspace-panel">{section}</div>,
}));
vi.mock('../components/settings/AccountsPanel', () => ({
  default: () => <div data-testid="accounts-panel" />,
}));
vi.mock('../components/settings/UserManualPanel', () => ({
  default: () => <div data-testid="user-manual-panel" />,
}));
vi.mock('../components/settings/FloorMapPanel', () => ({
  default: () => <div data-testid="floor-map-panel" />,
}));
vi.mock('../components/settings/AdminAccessPanel', () => ({
  default: () => <div data-testid="admin-access-panel" />,
}));

const mockedChange = vi.mocked(changePassword);

function renderSettings(path = '/settings') {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <NoticeProvider>
        <Settings />
      </NoticeProvider>
    </MemoryRouter>,
  );
}

describe('Settings password change', () => {
  beforeEach(() => {
    mockedChange.mockReset();
    auth.isAdmin = false;
  });

  it('confirms the change, clears the form and shows no error', async () => {
    const user = userEvent.setup();
    mockedChange.mockResolvedValue(undefined);
    renderSettings();

    const current = screen.getByLabelText('Current password');
    const next = screen.getByLabelText('New password');
    await user.type(current, 'OldPass123!');
    await user.type(next, 'NewPass456!');
    await user.click(screen.getByRole('button', { name: 'Update password' }));

    await waitFor(() => expect(screen.getByRole('dialog')).toHaveTextContent('Password changed.'));
    expect(mockedChange).toHaveBeenCalledWith('OldPass123!', 'NewPass456!');
    expect(current).toHaveValue('');
    expect(next).toHaveValue('');
    expect(document.querySelector('.alert.error')).toBeNull();
  });

  it('shows the server error next to the form', async () => {
    const user = userEvent.setup();
    mockedChange.mockRejectedValue(new Error('Current password is incorrect'));
    renderSettings();

    await user.type(screen.getByLabelText('Current password'), 'wrong-pass');
    await user.type(screen.getByLabelText('New password'), 'NewPass456!');
    await user.click(screen.getByRole('button', { name: 'Update password' }));

    expect(await screen.findByText('Current password is incorrect')).toHaveClass('alert', 'error');
  });
});

describe('Settings sections', () => {
  beforeEach(() => {
    auth.isAdmin = false;
    auth.itAdmin = false;
  });

  it('does not give an IT Admin who is not an Admin any configuration tabs', () => {
    auth.itAdmin = true;
    renderSettings('/settings?tab=approvals');
    expect(screen.getAllByRole('tab').map((t) => t.textContent)).toEqual(['Profile', 'User manual', 'Maps']);
    expect(screen.queryByTestId('workspace-panel')).toBeNull();
    expect(screen.queryByTestId('accounts-panel')).toBeNull();
    expect(screen.getByLabelText('Current password')).toBeInTheDocument();
  });

  it('gives an Admin one tab per kind of configuration', () => {
    auth.isAdmin = true;
    renderSettings();
    const tabs = screen.getAllByRole('tab').map((t) => t.textContent);
    expect(tabs).toEqual(['Profile', 'Users', 'Approval rules', 'User manual', 'Maps', 'Admin access']);
    expect(screen.getByRole('tab', { name: 'Profile' })).toHaveAttribute('aria-selected', 'true');
    expect(screen.queryByRole('tab', { name: 'Asset policies' })).toBeNull();
    expect(screen.queryByRole('tab', { name: 'Email' })).toBeNull();
    expect(screen.queryByRole('tab', { name: 'Integrations' })).toBeNull();
  });

  it('opens the section named in the address, so other pages can link to it', () => {
    auth.isAdmin = true;
    renderSettings('/settings?tab=approvals');
    expect(screen.getByRole('tab', { name: 'Approval rules' })).toHaveAttribute('aria-selected', 'true');
    expect(screen.getByTestId('workspace-panel')).toHaveTextContent('approvals');
  });

  it('falls back to Profile when the address names a removed section', () => {
    auth.isAdmin = true;
    renderSettings('/settings?tab=email');
    expect(screen.getByRole('tab', { name: 'Profile' })).toHaveAttribute('aria-selected', 'true');
    expect(screen.queryByTestId('workspace-panel')).toBeNull();
    expect(screen.getByLabelText('Current password')).toBeInTheDocument();
  });

  it('switches section when a tab is clicked', async () => {
    auth.isAdmin = true;
    const user = userEvent.setup();
    renderSettings();
    await user.click(screen.getByRole('tab', { name: 'Approval rules' }));
    expect(screen.getByTestId('workspace-panel')).toHaveTextContent('approvals');
    await user.click(screen.getByRole('tab', { name: 'Users' }));
    expect(screen.getByTestId('accounts-panel')).toBeInTheDocument();
  });

  it('never shows configuration to someone who is not an Admin', () => {
    renderSettings('/settings?tab=approvals');
    expect(screen.getAllByRole('tab').map((t) => t.textContent)).toEqual(['Profile', 'User manual', 'Maps']);
    expect(screen.queryByTestId('workspace-panel')).toBeNull();
    expect(screen.getByLabelText('Current password')).toBeInTheDocument();
  });

  it('lets every signed-in user open the user manual tab', async () => {
    const user = userEvent.setup();
    renderSettings();
    await user.click(screen.getByRole('tab', { name: 'User manual' }));
    expect(screen.getByTestId('user-manual-panel')).toBeInTheDocument();
    expect(screen.queryByLabelText('Current password')).toBeNull();
  });

  it('lets every signed-in user open the maps tab', async () => {
    const user = userEvent.setup();
    renderSettings();
    await user.click(screen.getByRole('tab', { name: 'Maps' }));
    expect(screen.getByTestId('floor-map-panel')).toBeInTheDocument();
    expect(screen.queryByLabelText('Current password')).toBeNull();
  });

  it('lets an Admin open the Admin access tab', async () => {
    auth.isAdmin = true;
    const user = userEvent.setup();
    renderSettings();
    await user.click(screen.getByRole('tab', { name: 'Admin access' }));
    expect(screen.getByTestId('admin-access-panel')).toBeInTheDocument();
    expect(screen.queryByLabelText('Current password')).toBeNull();
  });

  it('does not show Admin access to someone who is not an Admin', () => {
    renderSettings('/settings?tab=admin-access');
    expect(screen.queryByRole('tab', { name: 'Admin access' })).toBeNull();
    expect(screen.queryByTestId('admin-access-panel')).toBeNull();
    expect(screen.getByLabelText('Current password')).toBeInTheDocument();
  });
});
