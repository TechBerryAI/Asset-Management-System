import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { api } from '../api/client';
import type { AssetDetail as AssetDetailType, AssetHealth } from '../types';
import { NoticeProvider } from '../notice/NoticeContext';
import AssetDetail from './AssetDetail';

vi.mock('../api/client', () => ({
  api: vi.fn(),
  downloadFile: vi.fn(),
  fetchAuthorizedBlob: vi.fn(),
  triggerBlobDownload: vi.fn(),
}));

// Photo evidence is for Admin / IT Admin; the tests choose who is signed in.
const auth = vi.hoisted(() => ({ canHandlePhotoEvidence: false }));
vi.mock('../auth/AuthContext', () => ({
  useAuth: () => ({
    canRead: () => true,
    canWrite: () => true,
    canHandlePhotoEvidence: auth.canHandlePhotoEvidence,
  }),
}));

const mockedApi = vi.mocked(api);

function detail(overrides: Partial<AssetDetailType> = {}): AssetDetailType {
  return {
    id: 7,
    asset_code: 'AST-CPU-00001',
    asset_type: { id: 1, code: 'CPU', name: 'CPU' },
    vendor_id: 1,
    vendor_name: 'Tech Supplies',
    brand: 'Dell',
    model: 'Latitude 5440',
    serial_number: 'SN-AVAILABLE-001',
    purchase_date: '2025-04-10',
    purchase_cost: '80000.00',
    received_date: '2025-04-12',
    location: 'Mumbai Office',
    status: 'ASSIGNED',
    condition: 'Refurbished',
    notes: null,
    warranty_months: 12,
    warranty_expiry_date: '2026-04-10',
    warranty_status: 'ACTIVE',
    warranty_days_remaining: 40,
    attachments: [],
    specifications: {
      processor: 'Intel Core i5',
      ram: '16 GB',
    },
    repair_summary: { count: 1, total_cost: '1500.00' },
    current_assignment: {
      id: 4,
      assignment_code: 'ASN-00004',
      assignment_kind: 'employee',
      employee_id: 9,
      employee_code: 'EMP009',
      employee_name: 'Rahul Sharma',
      assigned_date: '2025-05-01',
      condition: 'Refurbished',
      remarks: null,
    },
    history: [
      {
        id: 1,
        action: 'PURCHASED',
        description: 'Purchased from Tech Supplies',
        performed_by: 'Admin User',
        timestamp: '2025-04-10T10:00:00Z',
        from_employee_name: null,
        to_employee_name: null,
      },
      {
        id: 2,
        action: 'ASSIGNED',
        description: 'Assigned to Rahul Sharma',
        performed_by: 'Admin User',
        timestamp: '2025-05-01T10:00:00Z',
        from_employee_name: null,
        to_employee_name: 'Rahul Sharma',
      },
    ],
    ...overrides,
  };
}

function healthyHealth(overrides: Partial<AssetHealth> = {}): AssetHealth {
  return {
    asset_id: 7,
    status: 'HEALTHY',
    summary: 'This asset has no significant health concerns.',
    reasons: [],
    indicators: [],
    repair_count: 0,
    repair_cost: '0.00',
    purchase_cost: '80000.00',
    ...overrides,
  };
}

// The audit trail the page shows (the asset's own change records, newest first).
const auditRecords = [
  {
    id: 2,
    created_at: '2025-05-01T10:00:00Z',
    entity_type: 'asset',
    action: 'ASSIGNED',
    summary: 'Assigned to Rahul Sharma',
    changes: [],
    actor_name: 'Admin User',
    source: 'USER',
    file_ids: [],
  },
  {
    id: 1,
    created_at: '2025-04-10T10:00:00Z',
    entity_type: 'asset',
    action: 'PURCHASED',
    summary: 'Purchased from Tech Supplies',
    changes: [],
    actor_name: 'Admin User',
    source: 'USER',
    file_ids: [],
  },
];

function mockPage(asset: AssetDetailType, health: AssetHealth | Error = healthyHealth()) {
  mockedApi.mockImplementation((path: string) => {
    if (path === '/api/assets/7') return Promise.resolve(asset);
    if (path === '/api/assets/7/history') return Promise.resolve(auditRecords);
    if (path === '/api/assets/7/health') {
      if (health instanceof Error) return Promise.reject(health);
      return Promise.resolve(health);
    }
    if (path === '/api/employees') return Promise.resolve([]);
    return Promise.reject(new Error(`unexpected ${path}`));
  });
}

function renderPage() {
  return render(
    <MemoryRouter initialEntries={['/assets/7']}>
      <Routes>
        <Route path="/assets/:id" element={<AssetDetail />} />
      </Routes>
    </MemoryRouter>,
  );
}

describe('AssetDetail page', () => {
  beforeEach(() => {
    mockedApi.mockReset();
  });

  it('keeps snapshot, assignment, history, specifications, and attachments together', async () => {
    mockPage(detail());

    renderPage();

    const snapshot = await screen.findByRole('region', { name: 'Asset snapshot' });
    const health = await screen.findByRole('region', { name: 'Asset health' });
    expect(snapshot.compareDocumentPosition(health)).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
    expect(await within(health).findByText('Healthy')).toBeInTheDocument();
    expect(snapshot).toBeInTheDocument();
    expect(snapshot.compareDocumentPosition(screen.getByRole('heading', { name: 'Audit trail' }))).toBe(
      Node.DOCUMENT_POSITION_FOLLOWING,
    );
    expect(screen.getByRole('heading', { name: 'Dell Latitude 5440' })).toBeInTheDocument();
    expect(screen.getAllByText('Rahul Sharma').length).toBeGreaterThan(0);
    expect(screen.getByRole('heading', { name: 'Current assignment' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Rahul Sharma' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Audit trail' })).toBeInTheDocument();
    expect(screen.getByText('Purchased from Tech Supplies')).toBeInTheDocument();
    expect(screen.getByText('Assigned to Rahul Sharma')).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Specifications' })).toBeInTheDocument();
    expect(screen.getByText('Intel Core i5')).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Attachments' })).toBeInTheDocument();
    expect(screen.getByText('No warranty card on this asset.')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Edit details' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Return' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Reassign' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Repair' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Dispose asset' })).toBeInTheDocument();
  });

  it('shows Not recorded for a stock-count asset without a serial', async () => {
    mockPage(detail({ serial_number: null, status: 'AVAILABLE', current_assignment: null }));

    renderPage();

    const serial = await screen.findByText('Serial');
    expect(within(serial.closest('div') as HTMLElement).getByText('Not recorded')).toBeInTheDocument();
  });

  it('still loads when the asset has history but no assignment, repairs, warranty, or attachments', async () => {
    mockPage(
      detail({
        status: 'AVAILABLE',
        condition: 'Refurbished',
        location: null,
        purchase_date: null,
        purchase_cost: null,
        warranty_status: 'NONE',
        warranty_days_remaining: null,
        warranty_expiry_date: null,
        warranty_months: null,
        current_assignment: null,
        repair_summary: { count: 0, total_cost: '0.00' },
        attachments: [],
        specifications: null,
      }),
      healthyHealth({
        purchase_cost: null,
        repair_count: 0,
        repair_cost: '0.00',
      }),
    );

    renderPage();

    expect(await screen.findByText('Not assigned')).toBeInTheDocument();
    const snapshot = screen.getByRole('region', { name: 'Asset snapshot' });
    const health = screen.getByRole('region', { name: 'Asset health' });
    expect(screen.getByText('Not specified')).toBeInTheDocument();
    expect(screen.getAllByText('Not available').length).toBeGreaterThan(0);
    expect(within(snapshot).getByText('No warranty')).toBeInTheDocument();
    expect(await within(health).findByText('Total Repair Cost')).toBeInTheDocument();
    expect(within(health).queryByText('No warranty')).not.toBeInTheDocument();
    expect(within(snapshot).queryByText('Repair cost')).not.toBeInTheDocument();
    expect(within(snapshot).queryByText('Repairs')).not.toBeInTheDocument();
    expect(within(health).getByText('Total Repair Cost').closest('div')).toHaveTextContent('₹0');
    expect(within(health).getByText('Total No. Of Repairs').closest('div')).toHaveTextContent('0');
    expect(screen.queryByRole('heading', { name: 'Current assignment' })).not.toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Audit trail' })).toBeInTheDocument();
    expect(screen.getByText('Purchased from Tech Supplies')).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Attachments' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Assign' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Return' })).not.toBeInTheDocument();
  });

  it('hides edit and lifecycle actions that do not apply to a dumped asset', async () => {
    mockPage(
      detail({
        status: 'DUMPED',
        current_assignment: null,
        repair_summary: { count: 2, total_cost: '4000' },
      }),
      healthyHealth(),
    );

    renderPage();

    expect(await screen.findByText('Dumped')).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'Edit details' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Repair' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Dispose asset' })).not.toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Audit trail' })).toBeInTheDocument();
    expect(within(screen.getByRole('region', { name: 'Asset snapshot' })).queryByText('Repair cost')).not.toBeInTheDocument();
    expect(within(screen.getByRole('region', { name: 'Asset snapshot' })).queryByText('Repairs')).not.toBeInTheDocument();
  });

  it('keeps the asset page working when health cannot be loaded', async () => {
    const user = userEvent.setup();
    let healthCalls = 0;
    mockedApi.mockImplementation((path: string) => {
      if (path === '/api/assets/7') return Promise.resolve(detail());
      if (path === '/api/assets/7/history') return Promise.resolve(auditRecords);
      if (path === '/api/assets/7/health') {
        healthCalls += 1;
        if (healthCalls === 1) return Promise.reject(new Error('health down'));
        return Promise.resolve(
          healthyHealth({
            status: 'CRITICAL',
            summary: 'This asset has a significant health problem.',
            reasons: ['5 completed repairs recorded'],
            repair_count: 5,
            repair_cost: '45000.00',
          }),
        );
      }
      if (path === '/api/employees') return Promise.resolve([]);
      return Promise.reject(new Error(`unexpected ${path}`));
    });

    renderPage();

    expect(await screen.findByText('Unable to load health information.')).toBeInTheDocument();
    expect(screen.getByRole('region', { name: 'Asset snapshot' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Audit trail' })).toBeInTheDocument();
    expect(screen.getByText('Purchased from Tech Supplies')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Return' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Repair' })).toBeInTheDocument();
    expect(screen.queryByText('health down')).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Retry' }));

    const health = await screen.findByRole('region', { name: 'Asset health' });
    expect(within(health).getByText('Critical')).toBeInTheDocument();
    expect(within(health).queryByText('Expired')).not.toBeInTheDocument();
    expect(within(health).getByText('5 completed repairs recorded')).toBeInTheDocument();
    expect(within(health).queryByText('Warranty has expired')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Return' })).toBeInTheDocument();
  });

  it('offers Mark as lost for an assigned asset and posts the form', async () => {
    const user = userEvent.setup();
    mockPage(detail());
    renderPage();

    await user.click(await screen.findByRole('button', { name: 'Mark as lost' }));
    expect(screen.getByText(/The current assignment will be closed/)).toBeInTheDocument();
    await user.type(screen.getByRole('textbox', { name: 'Reason' }), 'Left in a taxi');
    await user.click(screen.getByRole('button', { name: 'Confirm lost' }));

    const call = mockedApi.mock.calls.find(([path]) => path === '/api/lost');
    expect(call).toBeDefined();
    const body = JSON.parse(String((call?.[1] as RequestInit | undefined)?.body));
    expect(body).toMatchObject({ asset_id: 7, reason: 'Left in a taxi', remarks: null });
    expect(body.lost_date).toMatch(/^\d{4}-\d{2}-\d{2}$/);
  });

  it('shows Mark as found for a lost asset and hides actions that do not apply', async () => {
    const user = userEvent.setup();
    mockPage(
      detail({
        status: 'LOST',
        current_assignment: null,
        lost_at: '2026-02-03',
        lost_reason: 'Left in a taxi',
      }),
    );
    renderPage();

    expect(await screen.findByRole('button', { name: 'Mark as found' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Mark as lost' })).not.toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'Edit details' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Repair' })).not.toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'Assign' })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Dispose asset' })).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Mark as found' }));
    await user.selectOptions(screen.getByRole('combobox', { name: 'Condition' }), 'Fair');
    await user.type(screen.getByRole('textbox', { name: 'Reason (required)' }), 'Found in the store room');
    await user.click(screen.getByRole('button', { name: 'Confirm found' }));

    const call = mockedApi.mock.calls.find(([path]) => path === '/api/found');
    expect(call).toBeDefined();
    expect(JSON.parse(String((call?.[1] as RequestInit | undefined)?.body))).toMatchObject({
      asset_id: 7,
      condition: 'Fair',
      reason: 'Found in the store room',
      remarks: null,
    });
  });

  it('does not offer Mark as lost while the asset is under repair', async () => {
    mockPage(detail({ status: 'UNDER_REPAIR', current_assignment: null }));
    renderPage();

    expect(await screen.findByText('Under Repair')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Mark as lost' })).not.toBeInTheDocument();
  });
});

describe('AssetDetail action feedback', () => {
  beforeEach(() => {
    mockedApi.mockReset();
  });

  function mockAction(path: string, result: () => Promise<unknown>) {
    const asset = detail();
    mockedApi.mockImplementation((requested: string) => {
      if (requested === '/api/assets/7') return Promise.resolve(asset);
      if (requested === '/api/assets/7/health') return Promise.resolve(healthyHealth());
      if (requested === '/api/employees') return Promise.resolve([]);
      if (requested === path) return result();
      return Promise.reject(new Error(`unexpected ${requested}`));
    });
  }

  async function markLost() {
    const user = userEvent.setup();
    render(
      <NoticeProvider>
        <MemoryRouter initialEntries={['/assets/7']}>
          <Routes>
            <Route path="/assets/:id" element={<AssetDetail />} />
          </Routes>
        </MemoryRouter>
      </NoticeProvider>,
    );
    await user.click(await screen.findByRole('button', { name: 'Mark as lost' }));
    await user.type(screen.getByRole('textbox', { name: 'Reason' }), 'Left in a taxi');
    await user.click(screen.getByRole('button', { name: 'Confirm lost' }));
  }

  it('shows a failed action error inside the open window, not behind it', async () => {
    mockAction('/api/lost', () => Promise.reject(new Error('Lost date cannot be before the current assignment date')));
    await markLost();

    const message = await screen.findByText('Lost date cannot be before the current assignment date');
    expect(message.closest('.modal')).not.toBeNull();
    expect(screen.getByRole('button', { name: 'Confirm lost' })).toBeInTheDocument();
  });

  it('confirms a successful action with a notice', async () => {
    mockAction('/api/lost', () => Promise.resolve({ id: 7, asset_code: 'AST-CPU-00001', status: 'LOST' }));
    await markLost();

    expect(await screen.findByText('AST-CPU-00001 marked as lost.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Confirm lost' })).not.toBeInTheDocument();
  });
});

describe('AssetDetail return form', () => {
  beforeEach(() => {
    mockedApi.mockReset();
  });

  it('starts at the asset’s current condition instead of a fixed default', async () => {
    const user = userEvent.setup();
    mockPage(detail({ condition: 'Fair' }));
    renderPage();

    await user.click(await screen.findByRole('button', { name: 'Return' }));
    expect(screen.getByRole('combobox', { name: 'Condition' })).toHaveValue('Fair');
  });
});

describe('AssetDetail approval requests', () => {
  beforeEach(() => {
    mockedApi.mockReset();
  });

  const pending = {
    id: 31,
    reference_no: 'AM-APR-00031',
    request_type: 'DISPOSAL',
    status: 'PENDING',
    title: 'Dispose broken laptop',
    details: 'Motherboard failed',
    asset_id: 7,
    asset_code: 'AST-CPU-00001',
    item_description: null,
    specifications: null,
    quantity: null,
    estimated_cost: null,
    currency: 'INR',
    vendor_ids: [],
    rule_name: 'Disposal',
    current_step: 1,
    current_step_label: 'IT manager',
    round: 1,
    requested_by_user_id: 3,
    requested_by_name: 'Asha Rao',
    submitted_at: '2026-11-20T10:00:00Z',
    decided_at: null,
    completed_at: null,
    completion_note: null,
    created_at: '2026-11-20T10:00:00Z',
    updated_at: '2026-11-20T10:00:00Z',
    steps: [
      {
        id: 1, round: 1, step_no: 1, label: 'IT manager', status: 'PENDING', approver_names: ['Priya Menon'],
        time_limit_days: 2, due_at: '2026-11-24T10:00:00Z', reminded_at: null,
        acted_by_name: null, comment: null, acted_at: null,
      },
    ],
    documents: [],
    can_act: false,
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
  };

  function mockWithRequests(requests: unknown[]) {
    mockedApi.mockImplementation((path: string) => {
      if (path === '/api/assets/7') return Promise.resolve(detail({ status: 'AVAILABLE', current_assignment: null }));
      if (path === '/api/assets/7/health') return Promise.resolve(healthyHealth());
      if (path === '/api/approvals?asset_id=7') return Promise.resolve(requests);
      if (path === '/api/tickets?asset_id=7') return Promise.resolve([]);
      if (path === '/api/assets' || path === '/api/vendors' || path === '/api/employees') return Promise.resolve([]);
      return Promise.reject(new Error(`unexpected ${path}`));
    });
  }

  it('shows where each request for this asset stands, on the asset page', async () => {
    mockWithRequests([pending]);
    renderPage();
    expect(await screen.findByRole('heading', { name: 'Requests and tickets' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'AM-APR-00031' })).toHaveAttribute('href', '/approvals/31');
    expect(screen.getByText(/Waiting for IT manager: Priya Menon/)).toBeInTheDocument();
  });

  it('leaves the panel out when nothing was requested', async () => {
    mockWithRequests([]);
    renderPage();
    await screen.findByRole('heading', { name: 'Audit trail' });
    expect(screen.queryByRole('heading', { name: 'Requests and tickets' })).toBeNull();
  });

  it('offers no approval requests here: disposal and replacement are done directly', async () => {
    mockWithRequests([]);
    renderPage();
    expect(await screen.findByRole('button', { name: 'Dispose asset' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Request disposal' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Request replacement' })).not.toBeInTheDocument();
  });
});

describe('AssetDetail source invoice', () => {
  beforeEach(() => {
    mockedApi.mockReset();
  });

  const fromInvoice = {
    import_id: 12,
    reference_no: 'AM-INV-00012',
    invoice_no: 'QS/2026/0451',
    invoice_date: '2026-11-20',
    vendor_name: 'Quick Systems Pvt Ltd',
  };

  function mockAsset(asset: AssetDetailType) {
    mockedApi.mockImplementation((path: string) => {
      if (path === '/api/assets/7') return Promise.resolve(asset);
      if (path === '/api/assets/7/health') return Promise.resolve(healthyHealth());
      if (path === '/api/approvals?asset_id=7' || path === '/api/tickets?asset_id=7') return Promise.resolve([]);
      if (path === '/api/assets' || path === '/api/vendors' || path === '/api/employees') return Promise.resolve([]);
      return Promise.reject(new Error(`unexpected ${path}`));
    });
  }

  it('opens the original invoice PDF from the asset page', async () => {
    const { fetchAuthorizedBlob } = await import('../api/client');
    vi.mocked(fetchAuthorizedBlob).mockResolvedValue(new Blob(['%PDF-1.4'], { type: 'application/pdf' }));
    const createUrl = vi.fn(() => 'blob:invoice');
    Object.assign(URL, { createObjectURL: createUrl, revokeObjectURL: vi.fn() });
    mockAsset(detail({ source_invoice: fromInvoice }));
    const user = userEvent.setup();
    renderPage();
    const section = (await screen.findByRole('heading', { name: 'Attachments' })).closest('section') as HTMLElement;
    expect(within(section).getByText('Registered from invoice QS/2026/0451')).toBeInTheDocument();
    await user.click(within(section).getByRole('button', { name: 'View invoice' }));
    expect(fetchAuthorizedBlob).toHaveBeenCalledWith('/api/invoice-imports/12/file');
    expect(createUrl).toHaveBeenCalled();
  });

  it('shows nothing extra for an asset added by hand', async () => {
    mockAsset(detail({ source_invoice: null }));
    renderPage();
    const section = (await screen.findByRole('heading', { name: 'Attachments' })).closest('section') as HTMLElement;
    expect(within(section).queryByText(/Registered from invoice/)).toBeNull();
  });
});

describe('AssetDetail photo evidence on the return form', () => {
  beforeEach(() => {
    mockedApi.mockReset();
    auth.canHandlePhotoEvidence = false;
  });

  const rule = { stage: 'RETURN', label: 'Return by employee', required: true, min_photos: 3, applies: true };

  function mockReturn(returned: (body: unknown) => void = vi.fn()) {
    const asset = detail();
    mockedApi.mockImplementation((path: string, init?: RequestInit) => {
      if (path === '/api/assets/7') return Promise.resolve(asset);
      if (path === '/api/assets/7/history') return Promise.resolve(auditRecords);
      if (path === '/api/assets/7/health') return Promise.resolve(healthyHealth());
      if (path === '/api/employees') return Promise.resolve([]);
      if (path === '/api/assets/7/inspections') return Promise.resolve([]);
      if (path.startsWith('/api/inspections/template')) {
        return Promise.resolve({
          asset_id: 7,
          asset_code: 'AST-CPU-00001',
          kind: 'computer',
          rule,
          checklist: [],
          check_values: [],
          overall_conditions: ['Good', 'Damaged', 'Beyond repair'],
          photo_slots: ['Front', 'Back', 'Screen on'],
          previous_inspection_id: null,
        });
      }
      if (path === '/api/returns') {
        returned(JSON.parse(String(init?.body)));
        return Promise.resolve({ missing_accessories: [], unexpected_accessories: [] });
      }
      return Promise.reject(new Error(`unexpected ${path}`));
    });
    return returned;
  }

  function renderWithNotice() {
    return render(
      <NoticeProvider>
        <MemoryRouter initialEntries={['/assets/7']}>
          <Routes>
            <Route path="/assets/:id" element={<AssetDetail />} />
          </Routes>
        </MemoryRouter>
      </NoticeProvider>,
    );
  }

  function requested(prefix: string) {
    return mockedApi.mock.calls.some(([path]) => String(path).startsWith(prefix));
  }

  it('is not shown to someone who cannot handle photo evidence, and nothing is asked of the server for it', async () => {
    const user = userEvent.setup();
    const returned = mockReturn();
    renderWithNotice();

    await user.click(await screen.findByRole('button', { name: 'Return' }));
    expect(screen.getByRole('combobox', { name: 'Condition' })).toBeInTheDocument();
    expect(screen.queryByText(/Photo proof/)).not.toBeInTheDocument();
    expect(screen.queryByRole('checkbox', { name: /cannot provide the photos/i })).not.toBeInTheDocument();
    expect(requested('/api/inspections')).toBe(false);
    expect(requested('/api/assets/7/inspections')).toBe(false);
    expect(screen.queryByRole('heading', { name: 'Condition checks' })).not.toBeInTheDocument();

    // The server decides: the request carries no claim of its own.
    await user.click(screen.getByRole('button', { name: 'Confirm return' }));
    expect(returned).toHaveBeenCalledWith(expect.objectContaining({ inspection_id: null, photo_override_reason: null }));
  });

  it('shows an Admin the photo section, and refuses to save without the required photos', async () => {
    auth.canHandlePhotoEvidence = true;
    const user = userEvent.setup();
    const returned = mockReturn();
    renderWithNotice();

    await user.click(await screen.findByRole('button', { name: 'Return' }));
    expect(await screen.findByText(/Required: upload at least 3 photo/)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Confirm return' }));

    const message = await screen.findByText(/Return by employee needs at least 3 photo\(s\); 0 added/);
    expect(message.closest('.modal')).not.toBeNull();
    expect(returned).not.toHaveBeenCalled();
    expect(mockedApi.mock.calls.some(([path, init]) => path === '/api/inspections' && (init as RequestInit)?.method === 'POST')).toBe(false);
  });

  it('needs a reason to override, then records the override with the return and uploads no photo', async () => {
    auth.canHandlePhotoEvidence = true;
    const user = userEvent.setup();
    const returned = mockReturn();
    renderWithNotice();

    await user.click(await screen.findByRole('button', { name: 'Return' }));
    await user.click(await screen.findByRole('checkbox', { name: /cannot provide the photos/i }));
    expect(screen.getByText(/recorded as an override, not as photos/i)).toBeInTheDocument();

    // No reason: the return is not sent.
    await user.click(screen.getByRole('button', { name: 'Confirm return' }));
    expect((await screen.findAllByText('Enter the reason the photos cannot be provided.')).length).toBeGreaterThan(0);
    expect(returned).not.toHaveBeenCalled();

    await user.type(screen.getByRole('textbox', { name: /reason the photos cannot be provided/i }), '  Camera is broken  ');
    await user.click(screen.getByRole('button', { name: 'Confirm return' }));

    expect(returned).toHaveBeenCalledWith(
      expect.objectContaining({ asset_id: 7, inspection_id: null, photo_override_reason: 'Camera is broken' }),
    );
    expect(await screen.findByText('AST-CPU-00001 returned. It is now available.')).toBeInTheDocument();
    expect(mockedApi.mock.calls.some(([path]) => path === '/api/inspections')).toBe(false);
  });

  it('shows the server message when the server refuses the override', async () => {
    auth.canHandlePhotoEvidence = true;
    const user = userEvent.setup();
    mockReturn(() => {
      throw new Error('Photo evidence is handled by Admin or IT Admin users only.');
    });
    renderWithNotice();

    await user.click(await screen.findByRole('button', { name: 'Return' }));
    await user.click(await screen.findByRole('checkbox', { name: /cannot provide the photos/i }));
    await user.type(screen.getByRole('textbox', { name: /reason the photos cannot be provided/i }), 'Camera is broken');
    await user.click(screen.getByRole('button', { name: 'Confirm return' }));

    const message = await screen.findByText('Photo evidence is handled by Admin or IT Admin users only.');
    expect(message.closest('.modal')).not.toBeNull();
  });

  it('says when the audit list is only the newest records', async () => {
    mockedApi.mockImplementation((path: string) => {
      if (path === '/api/assets/7') return Promise.resolve(detail());
      if (path === '/api/assets/7/history') {
        return Promise.resolve({ items: auditRecords, total: 2500, limit: 2000, truncated: true });
      }
      if (path === '/api/assets/7/health') return Promise.resolve(healthyHealth());
      if (path === '/api/employees') return Promise.resolve([]);
      return Promise.reject(new Error(`unexpected ${path}`));
    });

    renderPage();

    expect(await screen.findByText('Purchased from Tech Supplies')).toBeInTheDocument();
    expect(screen.getByText(/at most the 2,000 newest records/)).toBeInTheDocument();
    const note = screen.getByText('Showing the latest 2,000 of 2,500 records. Older records are not in this list.');
    expect(note).toBeInTheDocument();
    expect(note.className).toContain('warning');
    expect(note.className.split(/\s+/)).not.toContain('error');
  });
});
