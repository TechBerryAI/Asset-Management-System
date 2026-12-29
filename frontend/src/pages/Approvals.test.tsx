import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { api } from '../api/client';
import { NoticeProvider } from '../notice/NoticeContext';
import type { ApprovalRequestRow } from '../types';
import ApprovalDetail from './ApprovalDetail';
import Approvals from './Approvals';

vi.mock('../api/client', () => ({
  api: vi.fn(),
  downloadFile: vi.fn(),
}));

vi.mock('../refresh/useSilentRefresh', () => ({ useSilentRefresh: () => undefined }));

vi.mock('../auth/AuthContext', () => ({
  useAuth: () => ({
    user: { id: 5, email: 'it@test.com', full_name: 'IT Manager', role: 'User', is_active: true, permissions: {} },
    isAdmin: false,
    canRead: (m: string) => m === 'approvals',
    canWrite: () => false,
  }),
}));

const mockedApi = vi.mocked(api);

function request(overrides: Partial<ApprovalRequestRow> = {}): ApprovalRequestRow {
  return {
    id: 12,
    reference_no: 'AM-APR-00012',
    request_type: 'PROCUREMENT',
    status: 'PENDING',
    title: 'Laptops for new joiners',
    details: 'Three engineers join in December',
    asset_id: null,
    asset_code: null,
    item_description: 'Dell Latitude 5450',
    specifications: null,
    quantity: 3,
    estimated_cost: '45000.00',
    currency: 'INR',
    vendor_ids: [],
    rule_name: 'Large purchase',
    current_step: 1,
    current_step_label: 'IT Manager',
    round: 1,
    requested_by_user_id: 9,
    requested_by_name: 'Asha Rao',
    submitted_at: '2026-11-25T05:00:00Z',
    decided_at: null,
    completed_at: null,
    completion_note: null,
    created_at: '2026-11-25T05:00:00Z',
    updated_at: '2026-11-25T05:00:00Z',
    steps: [
      {
        id: 1, round: 1, step_no: 1, label: 'IT Manager', status: 'PENDING', approver_names: ['IT Manager'],
        time_limit_days: 2, due_at: '2026-11-27T05:00:00Z', reminded_at: null,
        acted_by_name: null, comment: null, acted_at: null,
      },
      {
        id: 2, round: 1, step_no: 2, label: 'Finance', status: 'WAITING', approver_names: ['Finance'],
        time_limit_days: 2, due_at: null, reminded_at: null, 
        acted_by_name: null, comment: null, acted_at: null,
      },
    ],
    documents: [],
    can_act: true,
    can_edit: false,
    stage: 'DRAFT',
    stage_label: 'Draft',
    quotations: [],
    selected_quotation_id: null,
    quotation_requested_at: null,
    order_placed_at: null,
    order_reference: null,
    order_vendor_name: null,
    order_note: null,
    ordered_by: null,
    can_quote: false,
    can_order: false,
    can_complete: false,
    can_resend: false,
    can_reassign: false,
    quoted_amount: null,
    ...overrides,
  };
}

describe('Approvals list', () => {
  beforeEach(() => mockedApi.mockReset());

  it('shows the recommended quotation amount in the list when there is one', async () => {
    mockedApi.mockImplementation(async (path: string) => {
      if (path === '/api/approvals/waiting') return [request({ estimated_cost: null, quoted_amount: '64000.00' })];
      if (path === '/api/approvals/waiting/count') return { count: 1 };
      return [];
    });
    render(
      <MemoryRouter>
        <NoticeProvider>
          <Approvals />
        </NoticeProvider>
      </MemoryRouter>,
    );
    const row = (await screen.findByText('AM-APR-00012')).closest('tr')!;
    expect(within(row).getByText('₹64,000')).toBeInTheDocument();
  });

  it('shows the requests waiting for me with their stage and amount', async () => {
    mockedApi.mockImplementation(async (path: string) => {
      if (path === '/api/approvals/waiting') return [request()];
      if (path === '/api/approvals/waiting/count') return { count: 1 };
      if (path === '/api/approvals/mine') return [];
      return [];
    });
    render(
      <MemoryRouter>
        <NoticeProvider>
          <Approvals />
        </NoticeProvider>
      </MemoryRouter>,
    );
    const row = (await screen.findByText('AM-APR-00012')).closest('tr')!;
    expect(within(row).getByText('Laptops for new joiners')).toBeInTheDocument();
    expect(within(row).getByText('₹45,000')).toBeInTheDocument();
    expect(within(row).getByText('IT Manager')).toBeInTheDocument();
    expect(screen.getByRole('tab', { name: /Waiting for me/ })).toHaveTextContent('1');
    // No write access to approvals: no "New request" button.
    expect(screen.queryByRole('button', { name: 'New request' })).not.toBeInTheDocument();
  });
});

describe('Approval detail', () => {
  beforeEach(() => mockedApi.mockReset());

  /** The request page also loads the activity list; give it nothing unless a test says otherwise. */
  function mockDetail(value: unknown) {
    mockedApi.mockImplementation(async (path?: string) => (String(path).endsWith('/events') ? [] : value));
  }

  function renderDetail() {
    return render(
      <MemoryRouter initialEntries={['/approvals/12']}>
        <NoticeProvider>
          <Routes>
            <Route path="/approvals/:id" element={<ApprovalDetail />} />
          </Routes>
        </NoticeProvider>
      </MemoryRouter>,
    );
  }

  it('approves the current step and shows the next one', async () => {
    const user = userEvent.setup();
    mockedApi.mockImplementation(async (path: string, options?: RequestInit) => {
      if (String(path).endsWith('/events')) return [];
      if (path === '/api/approvals/12/approve') {
        expect(JSON.parse(String(options?.body))).toEqual({ comment: 'Budget is fine' });
        return request({
          current_step_label: 'Finance',
          can_act: false,
          steps: request().steps.map((s) =>
            s.step_no === 1
              ? { ...s, status: 'APPROVED', acted_by_name: 'IT Manager', acted_at: '2026-11-25T06:00:00Z', comment: 'Budget is fine' }
              : { ...s, status: 'PENDING' },
          ),
        });
      }
      return request();
    });
    renderDetail();
    await user.click(await screen.findByRole('button', { name: 'Approve' }));
    const dialog = screen.getByRole('dialog', { name: 'Approve request' });
    await user.type(within(dialog).getByRole('textbox'), 'Budget is fine');
    await user.click(within(dialog).getByRole('button', { name: 'Approve' }));
    await waitFor(() => expect(screen.getByText(/waiting for Finance/)).toBeInTheDocument());
    expect(screen.getByText('“Budget is fine”')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Approve' })).not.toBeInTheDocument();
  });

  it('lets the requester resend a late request', async () => {
    const user = userEvent.setup();
    mockedApi.mockImplementation(async (path: string, options?: RequestInit) => {
      if (String(path).endsWith('/events')) return [];
      if (path === '/api/approvals/12/resend') {
        expect(options?.method).toBe('POST');
        return request({ can_resend: false });
      }
      return request({ can_resend: true });
    });
    renderDetail();
    expect(await screen.findByText(/has not decided this request within its deadline/)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Resend to approvers' }));
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Resend to approvers' })).not.toBeInTheDocument());
    expect(screen.queryByText(/has not decided this request within its deadline/)).not.toBeInTheDocument();
  });

  it('lets an Admin add another approver to the waiting step', async () => {
    const user = userEvent.setup();
    mockedApi.mockImplementation(async (path: string, options?: RequestInit) => {
      if (String(path).endsWith('/events')) return [];
      if (path === '/api/approvals/approvers') {
        return [{ id: 7, name: 'Janavi Utekar', email: 'j@test.com', role: 'User', department: 'HR' }];
      }
      if (path === '/api/approvals/12/reassign') {
        expect(JSON.parse(String(options?.body))).toEqual({ user_id: 7, comment: 'Rahul is travelling' });
        return request({ can_reassign: true });
      }
      return request({ can_reassign: true });
    });
    renderDetail();
    await user.click(await screen.findByRole('button', { name: 'Add an approver' }));
    const dialog = screen.getByRole('dialog', { name: 'Add an approver to this step' });
    expect(within(dialog).getByRole('button', { name: 'Add approver' })).toBeDisabled();
    await user.selectOptions(await within(dialog).findByRole('combobox'), '7');
    await user.type(within(dialog).getByRole('textbox'), 'Rahul is travelling');
    await user.click(within(dialog).getByRole('button', { name: 'Add approver' }));
    expect(await screen.findByText('Approver added to this step.')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Done' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
  });

  it('names the person who decided a step', async () => {
    mockDetail(
      request({
        steps: request().steps.map((s) =>
          s.step_no === 1 ? { ...s, status: 'APPROVED', acted_by_name: 'Nikhil Raut', acted_at: '2026-11-25T06:00:00Z' } : { ...s, status: 'PENDING' },
        ),
      }),
    );
    renderDetail();
    expect(await screen.findByText(/Approved by Nikhil Raut/)).toBeInTheDocument();
    expect(screen.getAllByText(/the first to decide closes this step/).length).toBeGreaterThan(0);
  });

  it('shows Mark completed only when the server says this person may complete the request', async () => {
    const ordered = { status: 'APPROVED', can_act: false, stage: 'ORDERED', stage_label: 'Order placed', order_placed_at: '2026-12-01T05:00:00Z' } as const;
    mockDetail(request({ ...ordered, can_complete: false }));
    const { unmount } = renderDetail();
    await screen.findByRole('heading', { name: /AM-APR-00012/ });
    expect(screen.queryByRole('button', { name: 'Mark completed' })).not.toBeInTheDocument();
    unmount();

    // The page follows the server's answer, not the Approvals write level it can see (the mock above has none).
    mockDetail(request({ ...ordered, can_complete: true }));
    renderDetail();
    expect(await screen.findByRole('button', { name: 'Mark completed' })).toBeInTheDocument();
  });

  it('asks for a reason to reject and correction instructions to send back', async () => {
    const user = userEvent.setup();
    mockDetail(request());
    renderDetail();
    await user.click(await screen.findByRole('button', { name: 'Reject' }));
    expect(screen.getByLabelText('Reason for rejecting (required)')).toBeInTheDocument();
    await user.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Close' }));
    await user.click(screen.getByRole('button', { name: 'Send back' }));
    const dialog = screen.getByRole('dialog', { name: 'Send back for changes' });
    expect(within(dialog).getByLabelText('Correction instructions for the requester (required)')).toBeInTheDocument();
    expect(within(dialog).getByRole('button', { name: 'Send back' })).toBeDisabled();
  });

  it('says who already decided and refreshes the page when someone else acted first', async () => {
    const user = userEvent.setup();
    let decided = false;
    mockedApi.mockImplementation(async (path: string) => {
      if (String(path).endsWith('/events')) return [];
      if (path === '/api/approvals/12/approve') {
        decided = true;
        throw new Error('Operations approval was already approved by Nikhil Raut');
      }
      return decided
        ? request({
            can_act: false,
            steps: request().steps.map((s) =>
              s.step_no === 1 ? { ...s, status: 'APPROVED', acted_by_name: 'Nikhil Raut', acted_at: '2026-11-25T06:00:00Z' } : s,
            ),
          })
        : request();
    });
    renderDetail();
    await user.click(await screen.findByRole('button', { name: 'Approve' }));
    await user.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Approve' }));
    expect(await screen.findByText('Operations approval was already approved by Nikhil Raut')).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Approve' })).not.toBeInTheDocument());
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(screen.getByText(/Approved by Nikhil Raut/)).toBeInTheDocument();
  });

  it('lists what happened on the request, who did it and why', async () => {
    mockedApi.mockImplementation(async (path: string) =>
      String(path).endsWith('/events')
        ? [
            { id: 1, action: 'APPROVAL_SUBMITTED', summary: 'AM-APR-00012 submitted to Purchase (2 step(s))', reason: null, actor_name: 'IT Person', created_at: '2026-11-25T05:00:00Z' },
            { id: 2, action: 'APPROVAL_REASSIGNED', summary: 'Accounts approval reassigned to Janavi Utekar', reason: 'Manohar is travelling', actor_name: 'Local Admin', created_at: '2026-11-25T06:00:00Z' },
          ]
        : request(),
    );
    renderDetail();
    const activity = await screen.findByRole('region', { name: 'Activity' });
    expect(await within(activity).findByText(/reassigned to Janavi Utekar/)).toBeInTheDocument();
    expect(within(activity).getByText('“Manohar is travelling”')).toBeInTheDocument();
    expect(within(activity).getByText('Local Admin')).toBeInTheDocument();
  });

  it('will not reject without a comment', async () => {
    const user = userEvent.setup();
    mockDetail(request());
    renderDetail();
    await user.click(await screen.findByRole('button', { name: 'Reject' }));
    const dialog = screen.getByRole('dialog', { name: 'Reject request' });
    expect(within(dialog).getByRole('button', { name: 'Reject' })).toBeDisabled();
  });
});
