import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { api, fetchAuthorizedBlob } from '../api/client';
import type { AssetDetail, AssetType } from '../types';
import { NoticeProvider } from '../notice/NoticeContext';
import AssetForm from './AssetForm';

vi.mock('../api/client', () => ({
  api: vi.fn(),
  downloadFile: vi.fn().mockResolvedValue(undefined),
  fetchAuthorizedBlob: vi.fn(),
  triggerBlobDownload: vi.fn(),
}));

// No read access by default (as before); the invoice tests below turn invoice access on.
const access = vi.hoisted(() => ({ invoices: 'none' as 'write' | 'read' | 'none' }));

vi.mock('../auth/AuthContext', () => ({
  useAuth: () => ({
    canRead: (m: string) => (m === 'invoices' ? access.invoices !== 'none' : false),
    canWrite: (m: string) => (m === 'invoices' ? access.invoices === 'write' : true),
  }),
}));

const mockedApi = vi.mocked(api);

const types: AssetType[] = [
  { id: 5, code: 'MOUSE', name: 'mouse', useful_life_years: '3.00', track_lifecycle: true, asset_count: 6 },
];

function stockCountMouse(overrides: Partial<AssetDetail> = {}): AssetDetail {
  return {
    id: 9,
    asset_code: 'AST-MOUSE-00006',
    asset_type: types[0],
    vendor_id: null,
    vendor_name: null,
    brand: 'Not recorded',
    model: 'Not recorded',
    serial_number: null,
    purchase_date: null,
    purchase_cost: null,
    received_date: null,
    location: null,
    status: 'AVAILABLE',
    condition: 'New',
    notes: null,
    warranty_months: null,
    warranty_expiry_date: null,
    warranty_status: 'NONE',
    attachments: [],
    specifications: null,
    current_assignment: null,
    history: [],
    ...overrides,
  };
}

function renderAt(url: string, asset?: AssetDetail) {
  mockedApi.mockImplementation((path: string) => {
    if (path === '/api/assets/types') return Promise.resolve(types);
    if (asset && path === `/api/assets/${asset.id}`) return Promise.resolve(asset);
    return Promise.reject(new Error(`unexpected ${path}`));
  });
  return render(
    <NoticeProvider>
      <MemoryRouter initialEntries={[url]}>
        <Routes>
          <Route path="/assets/new" element={<AssetForm />} />
          <Route path="/assets/:id/edit" element={<AssetForm />} />
        </Routes>
      </MemoryRouter>
    </NoticeProvider>,
  );
}

describe('AssetForm', () => {
  beforeEach(() => {
    access.invoices = 'none';
    mockedApi.mockReset();
  });

  it('starts a new asset as New and requires its serial number', async () => {
    const user = userEvent.setup();
    renderAt('/assets/new');
    await user.selectOptions(await screen.findByRole('combobox', { name: 'Asset type' }), '5');

    expect(screen.getByRole('combobox', { name: 'Condition' })).toHaveValue('New');
    expect(screen.getByRole('textbox', { name: 'Serial number' })).toBeRequired();
  });

  it('lets a stock-count asset be saved before its serial is recorded', async () => {
    renderAt('/assets/9/edit', stockCountMouse());

    const serial = await screen.findByPlaceholderText('Not recorded yet');
    expect(serial).not.toBeRequired();
    expect(serial).toHaveValue('');
  });

  it('keeps a recorded serial required when editing', async () => {
    renderAt('/assets/9/edit', stockCountMouse({ serial_number: 'MS-123' }));

    expect(await screen.findByDisplayValue('MS-123')).toBeRequired();
  });
});

describe('Add asset: uploading a bill fills the form', () => {
  beforeEach(() => {
    mockedApi.mockReset();
    URL.createObjectURL = vi.fn(() => 'blob:bill');
    URL.revokeObjectURL = vi.fn();
  });

  const bill = {
    method: 'ocr',
    error: null,
    fields: { brand: 'Dell', model: 'Latitude 5450', serial_number: 'SN123', purchase_cost: '78500.00', purchase_date: '2026-11-20' },
    specs: { ram: '16 GB' },
    notes: ['This bill lists 2 units. The first one is filled in; upload the bill again for each of the others.'],
    unit_count: 2,
    invoice_no: 'QS/1',
    vendor_name: 'Quick Systems',
  };

  function renderWithBill(result: typeof bill = bill) {
    mockedApi.mockImplementation((path: string) => {
      if (path === '/api/assets/types') return Promise.resolve(types);
      if (path === '/api/invoice-imports/autofill') return Promise.resolve(result);
      return Promise.reject(new Error(`unexpected ${path}`));
    });
    return render(
      <NoticeProvider>
        <MemoryRouter initialEntries={['/assets/new']}>
          <Routes>
            <Route path="/assets/new" element={<AssetForm />} />
          </Routes>
        </MemoryRouter>
      </NoticeProvider>,
    );
  }

  it('has one form: no separate invoice tab, and the upload appears after the asset type', async () => {
    const user = userEvent.setup();
    renderWithBill();
    expect(await screen.findByRole('combobox', { name: 'Asset type' })).toBeInTheDocument();
    expect(screen.queryByRole('tab', { name: 'From an invoice PDF' })).toBeNull();
    expect(screen.queryByLabelText('Upload bill')).toBeNull();
    await user.selectOptions(screen.getByRole('combobox', { name: 'Asset type' }), '5');
    expect(screen.getByLabelText('Upload bill')).toBeInTheDocument();
  });

  it('fills the fields from the bill, marks them for checking and keeps the rest editable', async () => {
    const user = userEvent.setup();
    renderWithBill();
    await user.selectOptions(await screen.findByRole('combobox', { name: 'Asset type' }), '5');
    // View bill appears once a bill is uploaded.
    expect(screen.queryByRole('button', { name: 'View bill' })).toBeNull();
    await user.upload(screen.getByLabelText('Upload bill'), new File(['%PDF-1.4'], 'bill.pdf', { type: 'application/pdf' }));

    expect(await screen.findByText(/Filled from bill.pdf: Brand, Model, Serial number/)).toBeInTheDocument();
    expect(screen.getByRole('textbox', { name: /Brand/ })).toHaveValue('Dell');
    expect(screen.getByRole('textbox', { name: /Model/ })).toHaveValue('Latitude 5450');
    expect(screen.getByRole('textbox', { name: /Serial number/ })).toHaveValue('SN123');
    expect(screen.getByText(/lists 2 units/)).toBeInTheDocument();
    // The uploaded bill can be opened right here.
    await user.click(screen.getByRole('button', { name: 'View bill' }));
    await waitFor(() => expect(document.querySelector('iframe[title="bill.pdf"]')).not.toBeNull());
    const viewer = document.querySelector('.attachment-preview-modal') as HTMLElement;
    await user.click(within(viewer).getByRole('button', { name: 'Close' }));
    expect(document.querySelector('iframe[title="bill.pdf"]')).toBeNull();
    // The bill is attached to the asset to be registered.
    expect(screen.getAllByText('bill.pdf', { selector: '.file-name' }).length).toBeGreaterThan(0);

    await user.clear(screen.getByRole('textbox', { name: /Model/ }));
    await user.type(screen.getByRole('textbox', { name: /Model/ }), 'Latitude 5455');
    expect(screen.getByRole('textbox', { name: /Model/ })).toHaveValue('Latitude 5455');
  });

  it('applies the warranty the bill states and keeps what was typed where the bill read nothing', async () => {
    const user = userEvent.setup();
    renderWithBill({ ...bill, fields: { ...bill.fields, warranty_months: 36 } } as typeof bill);
    await user.selectOptions(await screen.findByRole('combobox', { name: 'Asset type' }), '5');
    await user.type(screen.getByRole('textbox', { name: /Location/ }), 'Pune office');
    await user.type(screen.getByRole('textbox', { name: /Notes/ }), 'Bought for the new joiners');
    await user.upload(screen.getByLabelText('Upload bill'), new File(['%PDF-1.4'], 'bill.pdf', { type: 'application/pdf' }));

    expect(await screen.findByText(/Filled from bill.pdf: .*Warranty/)).toBeInTheDocument();
    expect(screen.getByRole('combobox', { name: /Warranty period/ })).toHaveValue('36');
    // The bill read no location or notes, so what was typed stays.
    expect(screen.getByRole('textbox', { name: /Location/ })).toHaveValue('Pune office');
    expect(screen.getByRole('textbox', { name: /Notes/ })).toHaveValue('Bought for the new joiners');
  });

  it('says so when nothing could be matched, and leaves the form as it was', async () => {
    const user = userEvent.setup();
    renderWithBill({ ...bill, fields: {}, specs: {}, notes: ['Nothing could be matched on this bill. Enter the details by hand.'], unit_count: 0 } as unknown as typeof bill);
    await user.selectOptions(await screen.findByRole('combobox', { name: 'Asset type' }), '5');
    await user.type(screen.getByRole('textbox', { name: /Brand/ }), 'Typed by hand');
    await user.upload(screen.getByLabelText('Upload bill'), new File(['%PDF-1.4'], 'bill.pdf', { type: 'application/pdf' }));

    expect(await screen.findByText('Nothing could be matched on bill.pdf.')).toBeInTheDocument();
    expect(screen.getByRole('textbox', { name: /Brand/ })).toHaveValue('Typed by hand');
  });

  it('refuses a file that is not a PDF or an image without calling the server', async () => {
    const user = userEvent.setup({ applyAccept: false });
    renderWithBill();
    await user.selectOptions(await screen.findByRole('combobox', { name: 'Asset type' }), '5');
    await user.upload(screen.getByLabelText('Upload bill'), new File(['x'], 'notes.txt', { type: 'text/plain' }));
    expect(await screen.findByText('notes.txt must be a PDF, JPG, PNG or WEBP file.')).toBeInTheDocument();
    expect(mockedApi).not.toHaveBeenCalledWith('/api/invoice-imports/autofill', expect.anything());
  });

  it('lets the bill format be viewed here as well as downloaded', async () => {
    const user = userEvent.setup();
    vi.mocked(fetchAuthorizedBlob).mockResolvedValue(new Blob(['%PDF-1.4'], { type: 'application/pdf' }));
    renderWithBill();
    await user.selectOptions(await screen.findByRole('combobox', { name: 'Asset type' }), '5');
    await user.click(screen.getByRole('button', { name: 'View bill format' }));
    await waitFor(() => expect(document.querySelector('iframe[title="bill-format.pdf"]')).not.toBeNull());
    const [path, init] = vi.mocked(fetchAuthorizedBlob).mock.calls[0];
    expect(path).toBe('/api/invoice-imports/requirement-form');
    const sent = init as { method: string; json: { asset_type_id: number; fields: { key: string }[] } };
    expect(sent.method).toBe('POST');
    // Built from this type's own form fields.
    expect(sent.json.asset_type_id).toBe(5);
    expect(sent.json.fields.map((f) => f.key)).toEqual(
      expect.arrayContaining(['brand', 'model', 'serial_number', 'purchase_cost', 'warranty_months']),
    );
    // The download button is gone; the viewer has its own Download.
    expect(screen.queryByRole('button', { name: 'Bill format' })).toBeNull();
  });

  it('can open the bill while it is still being read', async () => {
    const user = userEvent.setup();
    let release: (value: unknown) => void = () => undefined;
    mockedApi.mockImplementation((path: string) => {
      if (path === '/api/assets/types') return Promise.resolve(types);
      return new Promise((resolve) => {
        release = resolve;
      });
    });
    render(
      <NoticeProvider>
        <MemoryRouter initialEntries={['/assets/new']}>
          <Routes>
            <Route path="/assets/new" element={<AssetForm />} />
          </Routes>
        </MemoryRouter>
      </NoticeProvider>,
    );
    await user.selectOptions(await screen.findByRole('combobox', { name: 'Asset type' }), '5');
    expect(screen.queryByRole('button', { name: 'View bill' })).toBeNull();
    await user.upload(screen.getByLabelText('Upload bill'), new File(['%PDF-1.4'], 'slow.pdf', { type: 'application/pdf' }));
    expect(await screen.findByText('Reading the bill…')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'View bill' })).toBeInTheDocument();
    release({ method: 'text', error: null, fields: {}, specs: {}, notes: [], unit_count: 0, invoice_no: null, vendor_name: null });
  });
});
