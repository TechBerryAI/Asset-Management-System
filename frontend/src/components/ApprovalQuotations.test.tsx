import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { api } from '../api/client';
import { NoticeProvider } from '../notice/NoticeContext';
import type { ApprovalRequestRow } from '../types';
import ApprovalQuotations from './ApprovalQuotations';

vi.mock('../api/client', () => ({ api: vi.fn() }));
vi.mock('../auth/AuthContext', () => ({ useAuth: () => ({ canRead: () => false }) }));
const mockedApi = vi.mocked(api);

function request(overrides: Partial<ApprovalRequestRow> = {}): ApprovalRequestRow {
  return {
    id: 5,
    reference_no: 'AM-APR-00005',
    request_type: 'PROCUREMENT',
    status: 'DRAFT',
    title: 'Laptops',
    details: 'Two joiners',
    asset_id: null,
    asset_code: null,
    item_description: 'Dell Latitude',
    specifications: null,
    quantity: 2,
    estimated_cost: null,
    currency: 'INR',
    vendor_ids: [1, 2],
    rule_name: null,
    current_step: null,
    current_step_label: null,
    round: 0,
    requested_by_user_id: 1,
    requested_by_name: 'IT',
    submitted_at: null,
    decided_at: null,
    completed_at: null,
    completion_note: null,
    created_at: '2026-11-01T00:00:00Z',
    updated_at: '2026-11-01T00:00:00Z',
    steps: [],
    documents: [],
    can_act: false,
    can_edit: true,
    stage: 'QUOTING',
    stage_label: 'Collecting quotations',
    quotations: [
      { id: 1, vendor_id: 1, vendor_name: 'Alpha Systems', amount: '125000.00', currency: 'INR', valid_until: null, delivery_days: 7, notes: null, recorded_by: 'IT', created_at: '2026-11-02T00:00:00Z', selected: false },
      { id: 2, vendor_id: 2, vendor_name: 'Beta Traders', amount: '118000.00', currency: 'INR', valid_until: null, delivery_days: null, notes: 'GST extra', recorded_by: 'IT', created_at: '2026-11-02T00:00:00Z', selected: true },
    ],
    selected_quotation_id: 2,
    quotation_requested_at: '2026-11-01T10:00:00Z',
    order_placed_at: null,
    order_reference: null,
    order_vendor_name: null,
    order_note: null,
    ordered_by: null,
    can_quote: true,
    can_order: false,
    can_complete: false,
    can_resend: false,
    can_reassign: false,
    quoted_amount: null,
    ...overrides,
  };
}

function show(req: ApprovalRequestRow, onChange = vi.fn()) {
  render(
    <NoticeProvider>
      <ApprovalQuotations req={req} onChange={onChange} />
    </NoticeProvider>,
  );
  return onChange;
}

describe('ApprovalQuotations', () => {
  beforeEach(() => mockedApi.mockReset());

  it('lets the requester compare quotations and recommend one', async () => {
    const user = userEvent.setup();
    mockedApi.mockResolvedValue(request());
    const onChange = show(request());
    expect(screen.getByText(/Recommended:/)).toHaveTextContent('Beta Traders');
    expect(screen.getByRole('radio', { name: 'Recommend Beta Traders' })).toBeChecked();
    await user.click(screen.getByRole('radio', { name: 'Recommend Alpha Systems' }));
    expect(mockedApi).toHaveBeenCalledWith('/api/approvals/5/quotations/1/select', { method: 'POST' });
    expect(onChange).toHaveBeenCalled();
  });

  it('records a quotation from a vendor typed in by name', async () => {
    const user = userEvent.setup();
    mockedApi.mockResolvedValue(request());
    show(request({ quotations: [], selected_quotation_id: null }));
    await user.type(screen.getByLabelText('Vendor name'), 'Local Shop');
    await user.type(screen.getByLabelText('Quoted amount (total, ₹)'), '5000');
    await user.click(screen.getByRole('button', { name: 'Add quotation' }));
    const [path, init] = mockedApi.mock.calls[0];
    expect(path).toBe('/api/approvals/5/quotations');
    expect(JSON.parse((init as { body: string }).body)).toMatchObject({ vendor_name: 'Local Shop', amount: '5000', vendor_id: null });
  });

  it('shows approvers the recommended quotation without editing controls', () => {
    show(request({ status: 'PENDING', stage: 'AWAITING_APPROVAL', can_quote: false, can_edit: false }));
    expect(screen.getByText('Recommended')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Add quotation' })).toBeNull();
    expect(screen.queryByRole('radio')).toBeNull();
  });

  it('lets IT place the order once approved, and shows it afterwards', async () => {
    const user = userEvent.setup();
    mockedApi.mockResolvedValue(request());
    show(request({ status: 'APPROVED', stage: 'ORDER_PENDING', can_quote: false, can_order: true }));
    await user.type(screen.getByLabelText('Order (PO) number'), 'PO-2026-014');
    await user.click(screen.getByRole('button', { name: 'Place order and send to vendor' }));
    const [path, init] = mockedApi.mock.calls[0];
    expect(path).toBe('/api/approvals/5/order');
    expect(JSON.parse((init as { body: string }).body)).toMatchObject({ order_reference: 'PO-2026-014' });
  });

  it('does not offer the order to anyone who may not place it', () => {
    show(request({ status: 'APPROVED', stage: 'ORDER_PENDING', can_quote: false, can_order: false }));
    expect(screen.queryByRole('button', { name: 'Place order and send to vendor' })).toBeNull();
    expect(screen.queryByLabelText('Order (PO) number')).toBeNull();
    expect(screen.getByText('Approved. Only an Admin or IT Admin places the order with the vendor.')).toBeInTheDocument();
  });

  it('shows the order that was placed', () => {
    show(
      request({
        status: 'APPROVED',
        stage: 'ORDERED',
        can_quote: false,
        order_placed_at: '2026-11-10T09:00:00Z',
        order_reference: 'PO-2026-014',
        order_vendor_name: 'Beta Traders',
        ordered_by: 'IT',
      }),
    );
    expect(screen.getByText('PO-2026-014')).toBeInTheDocument();
    expect(screen.getByText('Beta Traders', { selector: 'dd' })).toBeInTheDocument();
    expect(screen.queryByLabelText('Order (PO) number')).toBeNull();
  });
});
