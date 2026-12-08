import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { api } from '../api/client';
import { todayIsoDate } from '../format';
import type { SoftwareUsageEntry } from '../types';
import SoftwareUsagePanel from './SoftwareUsagePanel';

vi.mock('../api/client', () => ({
  api: vi.fn(),
}));

const mockedApi = vi.mocked(api);
const thisMonth = todayIsoDate().slice(0, 7);

function entry(month: string, amount: string, extra: Partial<SoftwareUsageEntry> = {}): SoftwareUsageEntry {
  return {
    id: Number(month.replace('-', '')),
    subscription_id: 7,
    month,
    amount,
    currency: 'USD',
    note: null,
    recorded_by: 'Admin User',
    updated_at: null,
    ...extra,
  };
}

function mockUsage(rows: SoftwareUsageEntry[]) {
  mockedApi.mockImplementation((path: string, init?: RequestInit) => {
    if (path === '/api/software/subscriptions/7/usage') return Promise.resolve(rows);
    if (init?.method === 'PUT' || init?.method === 'DELETE') return Promise.resolve(undefined);
    return Promise.reject(new Error(`unexpected ${path}`));
  });
}

function renderPanel(canEdit = true, onChanged = vi.fn()) {
  render(
    <SoftwareUsagePanel
      subscriptionId={7}
      planName="Pay as you go"
      currency="USD"
      startDate="2026-01-15"
      canEdit={canEdit}
      onChanged={onChanged}
    />,
  );
  return onChanged;
}

describe('SoftwareUsagePanel', () => {
  beforeEach(() => {
    mockedApi.mockReset();
  });

  it('lists what was recorded and gives people without write access no way to change it', async () => {
    mockUsage([entry('2026-11', '120.5', { note: 'INV-9' })]);
    renderPanel(false);

    const row = (await screen.findByText('November 2026')).closest('tr') as HTMLElement;
    expect(within(row).getByText('INV-9')).toBeInTheDocument();
    expect(within(row).getByText(/120\.50/)).toBeInTheDocument();
    expect(screen.getByText(/Only IT Admin and Operations can record usage/)).toBeInTheDocument();
    expect(screen.queryByLabelText('Month')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /save month|correct month/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /remove/i })).not.toBeInTheDocument();
  });

  it('records a month in the plan currency and tells the page to reload', async () => {
    const user = userEvent.setup();
    mockUsage([]);
    const onChanged = renderPanel();
    await screen.findByText('No usage recorded yet.');

    await user.type(screen.getByLabelText('Amount billed (USD)'), '250');
    await user.type(screen.getByLabelText('Note (optional)'), 'INV-1');
    await user.click(screen.getByRole('button', { name: 'Save month' }));

    await waitFor(() =>
      expect(mockedApi).toHaveBeenCalledWith(`/api/software/subscriptions/7/usage/${thisMonth}`, {
        method: 'PUT',
        body: JSON.stringify({ amount: '250', currency: 'USD', note: 'INV-1' }),
      }),
    );
    await waitFor(() => expect(onChanged).toHaveBeenCalled());
  });

  it('says it is a correction when the month already has an entry, and loads it for editing', async () => {
    const user = userEvent.setup();
    mockUsage([entry('2026-11', '100'), entry('2026-10', '80')]);
    renderPanel();
    await screen.findByText('November 2026');

    fireEvent.change(screen.getByLabelText('Month'), { target: { value: '2026-11' } });
    expect(screen.getByRole('button', { name: 'Correct month' })).toBeInTheDocument();
    expect(screen.getByText(/November 2026 already has/)).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Edit October 2026' }));
    expect(screen.getByLabelText('Month')).toHaveValue('2026-10');
    expect(screen.getByLabelText('Amount billed (USD)')).toHaveValue(80);
  });

  it('refuses an empty amount before calling the server', async () => {
    const user = userEvent.setup();
    mockUsage([]);
    renderPanel();
    await screen.findByText('No usage recorded yet.');

    fireEvent.submit(screen.getByRole('button', { name: 'Save month' }).closest('form') as HTMLFormElement);
    expect(await screen.findByText(/Enter the amount billed/)).toBeInTheDocument();
    expect(mockedApi.mock.calls.some(([, init]) => init?.method === 'PUT')).toBe(false);
    await user.type(screen.getByLabelText('Amount billed (USD)'), '0');
    expect(screen.getByLabelText('Amount billed (USD)')).toHaveValue(0);
  });

  it('shows the server message when a month is refused', async () => {
    const user = userEvent.setup();
    mockedApi.mockImplementation((_path: string, init?: RequestInit) => {
      if (init?.method === 'PUT') return Promise.reject(new Error('Usage cannot be recorded for a future month'));
      return Promise.resolve([]);
    });
    renderPanel();
    await screen.findByText('No usage recorded yet.');

    await user.type(screen.getByLabelText('Amount billed (USD)'), '5');
    await user.click(screen.getByRole('button', { name: 'Save month' }));
    expect(await screen.findByText('Usage cannot be recorded for a future month')).toBeInTheDocument();
  });

  it('asks before removing a month and removes only that month', async () => {
    const user = userEvent.setup();
    mockUsage([entry('2026-11', '100')]);
    renderPanel();

    await user.click(await screen.findByRole('button', { name: 'Remove November 2026' }));
    const dialog = screen.getByRole('dialog');
    expect(dialog).toHaveTextContent('November 2026');
    expect(mockedApi.mock.calls.some(([, init]) => init?.method === 'DELETE')).toBe(false);

    await user.click(within(dialog).getByRole('button', { name: 'Remove usage' }));
    await waitFor(() =>
      expect(mockedApi).toHaveBeenCalledWith('/api/software/subscriptions/7/usage/2026-11', { method: 'DELETE' }),
    );
  });
});
