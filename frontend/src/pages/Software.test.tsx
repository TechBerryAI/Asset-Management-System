import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { api } from '../api/client';
import type { SoftwareProductListItem } from '../types';
import { subscription } from '../test/softwareFixtures';
import Software from './Software';

vi.mock('../api/client', () => ({
  api: vi.fn(),
}));

vi.mock('../auth/AuthContext', () => ({
  useAuth: () => ({
    canRead: () => true,
    canWrite: () => true,
  }),
}));

vi.mock('../notice/NoticeContext', () => ({
  useNotice: () => ({ notify: vi.fn() }),
}));

const mockedApi = vi.mocked(api);

function listItem(overrides: Partial<SoftwareProductListItem> = {}): SoftwareProductListItem {
  const sub = subscription();
  return {
    id: 5,
    name: 'Figma',
    version: null,
    vendor_id: null,
    vendor_name: null,
    category: 'Design',
    software_type: 'SaaS',
    description: null,
    website: null,
    product_url: null,
    status: 'ACTIVE',
    owner_employee_id: null,
    owner_name: 'Alex Owner',
    department: 'AIML',
    notes: null,
    subscription_count: 1,
    open_allocated_quantity: 2,
    purchased_seats: 10,
    utilization_percent: '20.00',
    next_renewal_date: '2026-01-01',
    worst_renewal_state: sub.renewal_state,
    monthly_recurring_by_currency: { USD: '100.00' },
    subscriptions: [sub],
    ...overrides,
  };
}

function renderPage() {
  return render(
    <MemoryRouter>
      <Software />
    </MemoryRouter>,
  );
}

describe('Software page', () => {
  beforeEach(() => {
    mockedApi.mockReset();
    mockedApi.mockImplementation((path: string) => {
      if (path === '/api/software/products') {
        return Promise.resolve([
          listItem(),
          listItem({
            id: 6,
            name: 'Slack',
            category: 'Collaboration',
            owner_name: 'Sam Owner',
            subscriptions: [
              subscription({
                id: 21,
                product_id: 6,
                plan_name: 'Pro',
                stored_status: 'ACTIVE',
                effective_status: 'ACTIVE',
                renewal_state: 'AWAITING_CONFIRMATION',
                renewal_date: '2025-12-01',
              }),
            ],
            subscription_count: 1,
          }),
          listItem({
            id: 7,
            name: 'Draft tool',
            subscription_count: 0,
            subscriptions: [],
            purchased_seats: null,
            open_allocated_quantity: 0,
            next_renewal_date: null,
            worst_renewal_state: null,
            monthly_recurring_by_currency: {},
          }),
        ]);
      }
      return Promise.reject(new Error(`unexpected ${path}`));
    });
  });

  it('lists products like the assets page with search and add', async () => {
    renderPage();

    expect(await screen.findByRole('heading', { name: 'Software/Application' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Add software' })).toHaveAttribute('href', '/software/new');
    expect(screen.getByPlaceholderText(/search product/i)).toBeInTheDocument();

    expect(await screen.findByText('Figma')).toBeInTheDocument();
    expect(screen.getByText('Slack')).toBeInTheDocument();
    expect(screen.getByText('Draft tool')).toBeInTheDocument();
    expect(screen.getByText(/Showing 3 of 3 products/i)).toBeInTheDocument();
  });

  it('shows effective status and awaiting confirmation on the list', async () => {
    renderPage();

    const slack = (await screen.findByText('Slack')).closest('tr') as HTMLElement;
    expect(within(slack).getByText('Active')).toHaveClass('badge-green');
    expect(within(slack).getByText('Awaiting confirmation')).toBeInTheDocument();
    expect(within(slack).getByText('Pro')).toBeInTheDocument();
  });

  it('allows delete only when a product has no subscriptions', async () => {
    const user = userEvent.setup();
    renderPage();

    const draft = (await screen.findByText('Draft tool')).closest('tr') as HTMLElement;
    const draftDelete = within(draft).getByRole('button', { name: /Delete Draft tool/i });
    expect(draftDelete).toBeEnabled();

    const figma = screen.getByText('Figma').closest('tr') as HTMLElement;
    expect(within(figma).getByRole('button', { name: /Delete Figma/i })).toBeDisabled();

    await user.click(draftDelete);
    expect(screen.getByRole('heading', { name: 'Delete software' })).toBeInTheDocument();
  });
});
