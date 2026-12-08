import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { api } from '../api/client';
import type {
  AiAlert,
  AiNotCountedRow,
  AiOneTimeRow,
  AiSpendSummary,
  AiToolRow,
  AiTrendPoint,
  AiUsageRow,
} from '../types';
import AiSpend from './AiSpend';

vi.mock('../api/client', () => ({
  api: vi.fn(),
  downloadFile: vi.fn(),
}));

let access = { read: true, write: true };
vi.mock('../auth/AuthContext', () => ({
  useAuth: () => ({
    canRead: () => access.read,
    canWrite: () => access.write,
  }),
}));

const mockedApi = vi.mocked(api);

const summary: AiSpendSummary = {
  as_of: '2026-12-02',
  totals: [
    {
      currency: 'INR',
      monthly: '20000.00',
      annual: '240000.00',
      possible_saving_monthly: '3000.00',
      unpriced_plans: 1,
      usage_this_month: '0.00',
      usage_budget_not_reported: '0.00',
      one_time_this_month: '5000.00',
      one_time_this_year: '8000.00',
      combined_this_month: '25000.00',
    },
    {
      currency: 'USD',
      monthly: '40.00',
      annual: '480.00',
      possible_saving_monthly: '0.00',
      unpriced_plans: 0,
      usage_this_month: '150.00',
      usage_budget_not_reported: '300.00',
      one_time_this_month: '0.00',
      one_time_this_year: '0.00',
      combined_this_month: '190.00',
    },
  ],
  active_tools: 3,
  tools_added_this_month: 1,
  active_plans: 4,
  seats_bought: 18,
  seats_used: 11,
  unused_seats: 7,
  renewals_due_30_days: 1,
  usage_plans: 1,
  not_counted_plans: 2,
};

const tool: AiToolRow = {
  product_id: 1,
  product_name: 'ChatGPT',
  vendor_name: 'OpenAI',
  departments: ['Marketing'],
  currency: 'INR',
  plan_count: 1,
  seats_bought: 10,
  seats_used: 6,
  unused_seats: 4,
  monthly_cost: '20000.00',
  annual_cost: '240000.00',
  usage_this_month: '0.00',
  possible_saving_monthly: '0.00',
  next_renewal_date: null,
  onboarded_on: null,
  unpriced_plans: 0,
};

const trend: AiTrendPoint[] = [
  { month: '2026-11', monthly_by_currency: { INR: '19000.00' }, usage_by_currency: { INR: '500.00' }, one_time_by_currency: {} },
  { month: '2026-12', monthly_by_currency: { INR: '20000.00' }, usage_by_currency: {}, one_time_by_currency: { INR: '5000.00' } },
];

const alerts: AiAlert[] = [
  {
    kind: 'BUDGET_EXCEEDED',
    severity: 'critical',
    product_id: 2,
    product_name: 'OpenAI API',
    subscription_id: 9,
    plan_name: 'Pay as you go',
    message: 'OpenAI API · Pay as you go: USD 350.00 recorded for 2026-12, over the monthly budget of USD 300.00',
    currency: 'USD',
    amount: '50.00',
  },
  {
    kind: 'RENEWAL',
    severity: 'info',
    product_id: 1,
    product_name: 'ChatGPT',
    subscription_id: 4,
    plan_name: 'Team',
    message: 'ChatGPT · Team ends in 10 day(s) (2026-12-12) and will not renew on its own',
    currency: 'INR',
    amount: '20000.00',
  },
];

const usage: AiUsageRow[] = [
  {
    subscription_id: 9,
    product_id: 2,
    product_name: 'OpenAI API',
    plan_name: 'Pay as you go',
    department: 'Engineering',
    currency: 'USD',
    status: 'ACTIVE',
    this_month: '350.00',
    last_month: null,
    budget_monthly: '300.00',
    basis: 'ACTUAL',
    over_budget: true,
    last_recorded_month: '2026-12',
  },
];

const oneTime: AiOneTimeRow[] = [
  {
    subscription_id: 12,
    product_id: 3,
    product_name: 'Midjourney credits',
    plan_name: 'Top-up',
    vendor_name: 'Midjourney',
    department: 'Design',
    currency: 'INR',
    amount: '5000.00',
    charged_on: '2026-12-01',
    status: 'ACTIVE',
  },
];

const notCounted: AiNotCountedRow[] = [
  {
    subscription_id: 14,
    product_id: 4,
    product_name: 'Gemini',
    plan_name: 'Trial',
    department: 'Unassigned',
    status: 'TRIAL',
    currency: 'INR',
    monthly_cost: '1000.00',
    trial_end_date: '2026-12-12',
    renewal_date: null,
    reason: 'On trial. Counted once the plan is Active.',
  },
];

function mockApi(overrides: Record<string, unknown> = {}) {
  const responses: Record<string, unknown> = {
    '/api/ai-spend/summary': summary,
    '/api/ai-spend/by-tool': [tool],
    '/api/ai-spend/by-department': [],
    '/api/ai-spend/trend': trend,
    '/api/ai-spend/renewals': [],
    '/api/ai-spend/usage': usage,
    '/api/ai-spend/one-time': oneTime,
    '/api/ai-spend/not-counted': notCounted,
    '/api/ai-spend/alerts': alerts,
    ...overrides,
  };
  mockedApi.mockImplementation((path: string) =>
    path in responses ? Promise.resolve(responses[path]) : Promise.reject(new Error(`unexpected ${path}`)),
  );
}

function card(label: string) {
  return screen.getByText(label, { selector: 'span' }).closest('.stat-card') as HTMLElement;
}

function renderPage() {
  render(
    <MemoryRouter>
      <AiSpend />
    </MemoryRouter>,
  );
}

describe('AiSpend', () => {
  beforeEach(() => {
    mockedApi.mockReset();
    access = { read: true, write: true };
  });

  it('shows contracted, actual usage and one-time charges as three separate figures', async () => {
    mockApi();
    renderPage();
    await screen.findByText('Active AI tools', { selector: 'span' });

    expect(card('Monthly contracted')).toHaveTextContent('₹20,000');
    expect(card('Yearly contracted')).toHaveTextContent('₹2,40,000');
    expect(card('Actual usage this month')).toHaveTextContent('₹0');
    expect(card('One-time AI charges this month')).toHaveTextContent('₹5,000');
    expect(card('One-time AI charges this month')).toHaveTextContent('₹8,000 this year');
    // Neither the contracted nor the usage card carries a figure that belongs to another measure.
    expect(card('Monthly contracted')).not.toHaveTextContent('₹25,000');
    expect(card('Monthly contracted')).not.toHaveTextContent('₹5,000');
    expect(card('Actual usage this month')).not.toHaveTextContent('₹5,000');
  });

  it('names the sum Combined total, says how it is made, and never calls it actual', async () => {
    mockApi();
    renderPage();
    await screen.findByText('Active AI tools', { selector: 'span' });

    const combined = card('Combined total this month');
    expect(combined).toHaveTextContent('₹25,000');
    expect(combined).toHaveTextContent('Reference sum, not actual spend');
    expect(combined).toHaveTextContent('₹20,000 contracted + ₹0 usage + ₹5,000 one-time');
    expect(screen.queryByText('Actual this month')).not.toBeInTheDocument();
    expect(screen.queryByText(/^Actual spend$/)).not.toBeInTheDocument();
  });

  it('does not let usage or one-time charges change the monthly contracted figure', async () => {
    mockApi({
      '/api/ai-spend/summary': {
        ...summary,
        totals: [{ ...summary.totals[0], usage_this_month: '700.00', combined_this_month: '25700.00' }],
      },
    });
    renderPage();
    await screen.findByText('Active AI tools', { selector: 'span' });

    expect(card('Monthly contracted')).toHaveTextContent('₹20,000');
    expect(card('Actual usage this month')).toHaveTextContent('₹700');
    expect(card('One-time AI charges this month')).toHaveTextContent('₹5,000');
    expect(card('Combined total this month')).toHaveTextContent('₹25,700');
    expect(card('Combined total this month')).toHaveTextContent('₹20,000 contracted + ₹700 usage + ₹5,000 one-time');
  });

  it('shows other currencies without converting them and says what is left out of the totals', async () => {
    mockApi();
    renderPage();
    await screen.findByText('Active AI tools', { selector: 'span' });

    expect(screen.getByText(/not converted/)).toHaveTextContent('$40 contracted, $150 actual usage, $0 one-time');
    expect(screen.getByText(/not converted/)).not.toHaveTextContent('$190');
    expect(screen.getByText(/1 fixed plan\(s\) have no price recorded/)).toBeInTheDocument();
    expect(screen.getByText(/2 plan\(s\) on trial, pending or suspended are not counted/)).toBeInTheDocument();
  });

  it('shows a usage budget that was not reported as a budget, not as spend', async () => {
    mockApi({
      '/api/ai-spend/summary': {
        ...summary,
        totals: [{ ...summary.totals[0], usage_this_month: '0.00', usage_budget_not_reported: '300.00' }],
      },
    });
    renderPage();
    await screen.findByText('Active AI tools', { selector: 'span' });

    const usageCard = card('Actual usage this month');
    expect(usageCard).toHaveTextContent('₹0');
    expect(usageCard).toHaveTextContent('₹300 budgeted, not reported yet');
  });

  it('lists what needs attention, worst first, with links for people who can open Software', async () => {
    mockApi();
    renderPage();

    const section = within(await screen.findByLabelText('Needs attention'));
    const items = section.getAllByRole('listitem');
    expect(items[0]).toHaveTextContent('Over budget');
    expect(items[0]).toHaveClass('critical');
    expect(items[1]).toHaveTextContent('Renewal');
    expect(section.getByRole('link', { name: 'Open OpenAI API' })).toHaveAttribute('href', '/software/2?subscription=9');
  });

  it('shows no links into Software when the person cannot read it', async () => {
    access = { read: false, write: false };
    mockApi();
    renderPage();

    const section = within(await screen.findByLabelText('Needs attention'));
    expect(section.queryByRole('link')).not.toBeInTheDocument();
    expect(within(screen.getByLabelText('Usage and API plans')).queryByRole('link')).not.toBeInTheDocument();
  });

  it('offers Record usage to people who can write Software and only Open to the rest', async () => {
    mockApi();
    const { unmount } = render(
      <MemoryRouter>
        <AiSpend />
      </MemoryRouter>,
    );
    const table = within(await screen.findByLabelText('Usage and API plans'));
    expect(table.getByText('Over budget')).toBeInTheDocument();
    const record = table.getByRole('link', { name: 'Record usage for OpenAI API Pay as you go' });
    expect(record).toHaveAttribute('href', '/software/2?subscription=9');
    expect(record).toHaveTextContent('Record usage');
    unmount();

    access = { read: true, write: false };
    renderPage();
    const readOnly = within(await screen.findByLabelText('Usage and API plans'));
    expect(readOnly.queryByRole('link', { name: /record usage/i })).not.toBeInTheDocument();
    const open = readOnly.getByRole('link', { name: 'Open OpenAI API Pay as you go' });
    expect(open).toHaveTextContent(/^Open$/);
    expect(readOnly.queryByText('Record usage')).not.toBeInTheDocument();
  });

  it('lists one-time purchases and not-counted plans in their own sections', async () => {
    mockApi();
    renderPage();

    const purchases = within(await screen.findByLabelText('One-time AI charges'));
    expect(purchases.getByText('Midjourney credits')).toBeInTheDocument();
    expect(purchases.getByText('₹5,000')).toBeInTheDocument();
    const waiting = within(screen.getByLabelText('Not counted yet'));
    expect(waiting.getByText('Gemini')).toBeInTheDocument();
    expect(waiting.getByText('Trial', { selector: '.badge' })).toBeInTheDocument();
    expect(waiting.getByText('On trial. Counted once the plan is Active.')).toBeInTheDocument();
  });

  it('says so when there is nothing in a section', async () => {
    mockApi({
      '/api/ai-spend/usage': [],
      '/api/ai-spend/one-time': [],
      '/api/ai-spend/not-counted': [],
      '/api/ai-spend/alerts': [],
    });
    renderPage();

    expect(await screen.findByText('Nothing needs attention right now.')).toBeInTheDocument();
    expect(screen.getByText('No usage-based AI plans.')).toBeInTheDocument();
    expect(screen.getByText('No one-time or perpetual AI purchases.')).toBeInTheDocument();
    expect(screen.getByText('Every AI plan is either counted or ended.')).toBeInTheDocument();
  });

  it('shows the trend one measure at a time and lists the combined total last', async () => {
    const user = userEvent.setup();
    mockApi();
    renderPage();
    await screen.findByText('Active AI tools', { selector: 'span' });

    const views = within(screen.getByRole('group', { name: 'Measure shown' })).getAllByRole('button');
    expect(views.map((b) => b.textContent)).toEqual([
      'Monthly contracted',
      'Actual usage',
      'One-time AI charges',
      'Combined total',
    ]);
    expect(screen.getByRole('button', { name: 'Monthly contracted' })).toHaveAttribute('aria-pressed', 'true');
    await user.click(screen.getByRole('button', { name: 'Actual usage' }));
    expect(screen.getByRole('button', { name: 'Actual usage' })).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByRole('img')).toHaveAccessibleName(/Actual usage in INR/);
    await user.click(screen.getByRole('button', { name: 'Combined total' }));
    expect(screen.getByRole('img')).toHaveAccessibleName(/Combined total in INR/);

    await user.click(screen.getByRole('button', { name: 'Show as table' }));
    const december = screen.getByText('Dec 26').closest('tr') as HTMLElement;
    const cells = within(december).getAllByRole('cell').map((c) => c.textContent);
    expect(cells).toEqual(['Dec 26', '₹20,000', '₹0', '₹5,000', '₹25,000']);
    const headings = within(december.closest('table') as HTMLElement).getAllByRole('columnheader').map((h) => h.textContent);
    expect(headings).toEqual([
      'Month',
      'Monthly contracted (INR)',
      'Actual usage (INR)',
      'One-time AI charges (INR)',
      'Combined total (INR)',
    ]);
  });

  it('shows the error when AI spend cannot be loaded', async () => {
    mockedApi.mockRejectedValue(new Error('AI spend is unavailable'));
    renderPage();
    await waitFor(() => expect(screen.getByText('AI spend is unavailable')).toBeInTheDocument());
  });
});
