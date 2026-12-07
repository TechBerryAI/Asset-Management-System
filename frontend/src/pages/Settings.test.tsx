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
    // The Admin role or the IT Admin department may change the photo rules.
    canManagePhotoRules: auth.isAdmin || auth.itAdmin,
  }),
}));

// The configuration panels load their own data; here only the tab that shows them matters.
vi.mock('../components/settings/WorkspacePanel', () => ({
  default: ({ section }: { section: string }) => <div data-testid="workspace-panel">{section}</div>,
}));
vi.mock('../components/settings/AccountsPanel', () => ({
  default: () => <div data-testid="accounts-panel" />,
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

    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('Password changed.'));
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

  it('gives an IT Admin who is not an Admin the photo rules and nothing else', async () => {
    auth.itAdmin = true;
    const user = userEvent.setup();
    renderSettings();
    expect(screen.getAllByRole('tab').map((t) => t.textContent)).toEqual(['Profile', 'Asset policies']);
    await user.click(screen.getByRole('tab', { name: 'Asset policies' }));
    expect(screen.getByTestId('workspace-panel')).toHaveTextContent('policies');
    expect(screen.queryByRole('tab', { name: 'Users' })).toBeNull();
    expect(screen.queryByTestId('accounts-panel')).toBeNull();
  });

  it('keeps the other configuration tabs out of reach of an IT Admin who is not an Admin', () => {
    auth.itAdmin = true;
    renderSettings('/settings?tab=email');
    expect(screen.queryByTestId('workspace-panel')).toBeNull();
    expect(screen.getByRole('tab', { name: 'Profile' })).toHaveAttribute('aria-selected', 'true');
    expect(screen.getByLabelText('Current password')).toBeInTheDocument();
  });

  it('gives an Admin one tab per kind of configuration', () => {
    auth.isAdmin = true;
    renderSettings();
    const tabs = screen.getAllByRole('tab').map((t) => t.textContent);
    expect(tabs).toEqual(['Profile', 'Users', 'Approval rules', 'Asset policies', 'Email', 'Integrations']);
    expect(screen.getByRole('tab', { name: 'Profile' })).toHaveAttribute('aria-selected', 'true');
  });

  it('opens the section named in the address, so other pages can link to it', () => {
    auth.isAdmin = true;
    renderSettings('/settings?tab=integrations');
    expect(screen.getByRole('tab', { name: 'Integrations' })).toHaveAttribute('aria-selected', 'true');
    expect(screen.getByTestId('workspace-panel')).toHaveTextContent('integrations');
  });

  it('switches section when a tab is clicked', async () => {
    auth.isAdmin = true;
    const user = userEvent.setup();
    renderSettings();
    await user.click(screen.getByRole('tab', { name: 'Asset policies' }));
    expect(screen.getByTestId('workspace-panel')).toHaveTextContent('policies');
    await user.click(screen.getByRole('tab', { name: 'Users' }));
    expect(screen.getByTestId('accounts-panel')).toBeInTheDocument();
  });

  it('never shows configuration to someone who is not an Admin', () => {
    renderSettings('/settings?tab=email');
    expect(screen.queryByRole('tab')).toBeNull();
    expect(screen.queryByTestId('workspace-panel')).toBeNull();
    expect(screen.getByLabelText('Current password')).toBeInTheDocument();
  });
});
