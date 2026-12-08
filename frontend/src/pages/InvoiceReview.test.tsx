import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { api, fetchAuthorizedBlob } from '../api/client';
import type { InvoiceImportRow } from '../types';
import InvoiceReview from './InvoiceReview';

vi.mock('../api/client', () => ({
  api: vi.fn(),
  fetchAuthorizedBlob: vi.fn(),
}));

const notify = vi.fn();
vi.mock('../notice/NoticeContext', () => ({ useNotice: () => ({ notify }) }));

const auth = vi.hoisted(() => ({ write: true }));
vi.mock('../auth/AuthContext', () => ({
  useAuth: () => ({ canRead: () => true, canWrite: () => auth.write }),
}));

const mockedApi = vi.mocked(api);

// Every value is different from every other, so a value in the wrong field cannot go unnoticed.
function invoice(overrides: Partial<InvoiceImportRow> = {}): InvoiceImportRow {
  return {
    id: 7,
    reference_no: 'AM-INV-00007',
    file_id: 70,
    status: 'READY_FOR_REVIEW',
    vendor_id: 3,
    vendor_name: 'Kestrelon Demo Traders Pvt Ltd',
    vendor_gstin: '27TESTK1001A1Z1',
    invoice_no: 'INV-2026-0042',
    invoice_date: '2026-11-12',
    due_date: '2026-11-27',
    po_number: 'PO-2026-1187',
    subtotal: '100000.00',
    cgst: '9000.00',
    sgst: '8500.00',
    igst: null,
    tax_total: '17500.00',
    grand_total: '117500.00',
    currency: 'INR',
    extraction_method: 'text',
    extracted: {
      header: {
        vendor_name: 'Kestrelon Demo Traders Pvt Ltd',
        vendor_gstin: '27TESTK1001A1Z1',
        invoice_no: 'INV-2026-0042',
        invoice_date: '2026-11-12',
        due_date: '2026-11-27',
        po_number: 'PO-2026-1187',
        subtotal: '100000.00',
        cgst: '9000.00',
        sgst: '8500.00',
        tax_total: '17500.00',
        grand_total: '117500.00',
        currency: 'INR',
        customer_name: 'Orchid Test Industries Pvt Ltd',
        customer_gstin: '27TESTC9001F1Z6',
        payment_terms: 'Net 15 days',
      },
      lines: [],
      serials: [],
    },
    confidence: { invoice_no: 'high', po_number: 'high', grand_total: 'high', vendor_name: 'low', cgst: 'high', sgst: 'high' },
    issues: [],
    uploaded_by: 'Admin User',
    reviewed_by: null,
    approved_by: null,
    approved_at: null,
    rejected_reason: null,
    error: null,
    created_at: '2026-12-03T05:00:00Z',
    updated_at: '2026-12-03T05:00:00Z',
    items: [],
    can_approve: false,
    ...overrides,
  };
}

function serve(row: InvoiceImportRow, saved?: InvoiceImportRow, types: { id: number; code: string; name: string }[] = []) {
  mockedApi.mockImplementation(async (path: string, options?: RequestInit) => {
    if (path === '/api/vendors') return [{ id: 3, name: 'Kestrelon Demo Traders Pvt Ltd' }] as never;
    if (path === '/api/assets/types') return types as never;
    if (path === '/api/invoice-imports/7' && options?.method === 'PUT') return (saved ?? row) as never;
    if (path === '/api/invoice-imports/7') return row as never;
    throw new Error(`unexpected ${path}`);
  });
}

async function show(row: InvoiceImportRow, saved?: InvoiceImportRow, types?: { id: number; code: string; name: string }[]) {
  serve(row, saved, types);
  render(
    <MemoryRouter initialEntries={['/assets/invoices/7']}>
      <Routes>
        <Route path="/assets/invoices/:id" element={<InvoiceReview />} />
      </Routes>
    </MemoryRouter>,
  );
  await screen.findByRole('heading', { name: 'Invoice details' });
}

const field = (label: string) => screen.getByLabelText(label) as HTMLInputElement;
const rowOf = (label: string) => screen.getByLabelText(label).closest('tr') as HTMLElement;

describe('InvoiceReview field mapping', () => {
  beforeEach(() => {
    auth.write = true;
    notify.mockReset();
    vi.mocked(fetchAuthorizedBlob).mockResolvedValue(new Blob(['%PDF-'], { type: 'application/pdf' }));
    URL.createObjectURL = vi.fn(() => 'blob:invoice');
    URL.revokeObjectURL = vi.fn();
  });

  it('puts every value in its own field and shows the same value next to it as read from the PDF', async () => {
    await show(invoice());
    const expected: [string, string][] = [
      ['Invoice number', 'INV-2026-0042'],
      ['Invoice date', '2026-11-12'],
      ['Due date', '2026-11-27'],
      ['PO number', 'PO-2026-1187'],
      ['Currency', 'INR'],
      ['Taxable value', '100000.00'],
      ['CGST', '9000.00'],
      ['SGST', '8500.00'],
      ['IGST', ''],
      ['Total tax', '17500.00'],
      ['Invoice total', '117500.00'],
    ];
    for (const [label, value] of expected) {
      expect(field(label).value, label).toBe(value);
      if (value) expect(within(rowOf(label)).getByText(value), `${label} as read from the PDF`).toBeInTheDocument();
    }
    expect((screen.getByLabelText('Vendor') as HTMLSelectElement).value).toBe('3');
    // A CGST+SGST invoice has no IGST: the row says so instead of claiming someone entered it.
    expect(within(rowOf('IGST')).getByText('Not on invoice')).toBeInTheDocument();
    expect(within(rowOf('CGST')).queryByText('Not on invoice')).toBeNull();
  });

  it('never lets two different invoice values share a field', async () => {
    await show(invoice());
    const values = ['Invoice number', 'PO number', 'Taxable value', 'CGST', 'SGST', 'Total tax', 'Invoice total'].map((l) => field(l).value);
    expect(new Set(values).size).toBe(values.length);
    expect(field('Invoice number').value).not.toBe(field('PO number').value);
    expect(field('CGST').value).not.toBe(field('SGST').value);
    expect(field('Invoice total').value).not.toBe(field('Taxable value').value);
    expect(field('Invoice total').value).not.toBe(field('Total tax').value);
  });

  it('shows the buyer apart from the vendor and the other things read from the PDF', async () => {
    await show(invoice());
    expect(screen.getByLabelText('Vendor')).toBeInTheDocument();
    const extras = screen.getByTestId('invoice-extras');
    expect(extras).toHaveTextContent('Billed to: Orchid Test Industries Pvt Ltd · 27TESTC9001F1Z6');
    expect(extras).toHaveTextContent('Payment terms: Net 15 days');
    expect(within(rowOf('Vendor')).getByText(/Kestrelon Demo Traders Pvt Ltd · 27TESTK1001A1Z1/)).toBeInTheDocument();
    expect(within(rowOf('Vendor')).queryByText(/Orchid/)).toBeNull();
  });

  it('marks the fields a warning is about, not only the one it is filed under', async () => {
    await show(
      invoice({
        issues: [
          { level: 'warning', field: 'grand_total', fields: ['grand_total', 'subtotal', 'tax_total'], line: null, message: 'Taxable value (100,000.00) plus tax (17,500.00) comes to 117,500.00, but the invoice total is 118,000.00.' },
          { level: 'warning', field: 'cgst', fields: ['cgst', 'sgst'], line: null, message: 'CGST (9,000.00) and SGST (8,500.00) should be equal.' },
          { level: 'error', field: 'po_number', fields: ['po_number'], line: null, message: 'PO number is missing.' },
        ],
      }),
    );
    for (const label of ['Invoice total', 'Taxable value', 'Total tax', 'CGST', 'SGST']) {
      expect(within(rowOf(label)).getByText('Check'), label).toBeInTheDocument();
    }
    expect(within(rowOf('PO number')).getByText('Needs fixing')).toBeInTheDocument();
    expect(within(rowOf('Invoice number')).getByText('Read from invoice')).toBeInTheDocument();
    expect(within(rowOf('IGST')).queryByText('Check')).toBeNull();
    expect(screen.getByText(/comes to 117,500.00, but the invoice total is 118,000.00/)).toBeInTheDocument();
  });

  it('says how sure the scan reader was and that a poor scan needs every value checked', async () => {
    await show(
      invoice({
        extraction_method: 'ocr',
        extracted: { header: { customer_name: 'Orchid Test Industries Pvt Ltd' }, ocr: { mean: 0.815, scores: {} } },
        confidence: { grand_total: 'low' },
        issues: [{ level: 'warning', field: 'file', fields: ['file'], line: null, message: 'This scan is of poor quality (the reader was 82% sure on average). Check every value against the PDF.' }],
      }),
    );
    expect(screen.getByTestId('invoice-extras')).toHaveTextContent('Scan read confidence: 82%');
    expect(screen.getByText(/poor quality/)).toBeInTheDocument();
    expect(within(rowOf('Invoice total')).getByText('Check')).toBeInTheDocument();
  });

  it('saves each corrected value under its own name and shows it again after the reload', async () => {
    const user = userEvent.setup();
    const reloaded = invoice({ invoice_no: 'INV-2026-0043', cgst: '9100.25', sgst: '9100.25', tax_total: '18201.00', grand_total: '118201.00', confidence: { invoice_no: 'entered', cgst: 'entered', grand_total: 'entered' } });
    await show(invoice(), reloaded);
    await user.clear(field('Invoice number'));
    await user.type(field('Invoice number'), 'INV-2026-0043');
    await user.clear(field('CGST'));
    await user.type(field('CGST'), '9100.25');
    await user.clear(field('SGST'));
    await user.type(field('SGST'), '9100.25');
    await user.clear(field('Currency'));
    await user.type(field('Currency'), 'inr');
    await user.click(screen.getByRole('button', { name: 'Save corrections' }));

    await waitFor(() => expect(notify).toHaveBeenCalledWith('Corrections saved and checked again.'));
    const put = mockedApi.mock.calls.find(([, options]) => (options as RequestInit | undefined)?.method === 'PUT');
    expect(put).toBeDefined();
    const sent = JSON.parse(String((put![1] as RequestInit).body));
    expect(sent).toMatchObject({
      vendor_id: 3,
      invoice_no: 'INV-2026-0043',
      po_number: 'PO-2026-1187',
      invoice_date: '2026-11-12',
      due_date: '2026-11-27',
      currency: 'INR',
      subtotal: '100000.00',
      cgst: '9100.25',
      sgst: '9100.25',
      igst: null,
      tax_total: '17500.00',
      grand_total: '117500.00',
    });
    expect(field('Invoice number').value).toBe('INV-2026-0043');
    expect(field('PO number').value).toBe('PO-2026-1187');
    expect(field('CGST').value).toBe('9100.25');
    expect(field('Invoice total').value).toBe('118201.00');
    expect(within(rowOf('Invoice number')).getByText('Entered')).toBeInTheDocument();
    expect(within(rowOf('Invoice total')).getByText('Entered')).toBeInTheDocument();
  });

  it('shows the asset type each unit was given, leaves an unclassified unit on Choose, and keeps a person\'s choice', async () => {
    const user = userEvent.setup();
    const types = [
      { id: 5, code: 'KEYBD', name: 'Keyboard' },
      { id: 6, code: 'MOUSE', name: 'Mouse' },
    ];
    const unit = (id: number, asset_type_id: number | null, brand: string, model: string) => ({
      id, line_no: id, description: null, asset_type_id, brand, model, serial_number: `SYN-${id}`, unit_price: '500.00',
      tax_amount: null, warranty_months: 12, processor: null, ram: null, storage: null,
    });
    const row = invoice({
      items: [unit(1, 5, 'Logitech', 'K120'), unit(2, 6, 'Logitech', 'M221'), unit(3, null, 'TP-Link', 'TL-SG1024D')],
      issues: [{ level: 'error', field: 'asset_type_id', fields: ['asset_type_id'], line: 3, message: 'Choose the asset type.' }],
    });
    await show(row, undefined, types);
    const chosen = (n: number) => {
      const select = screen.getByLabelText(`Unit ${n} asset type`) as HTMLSelectElement;
      return [select.value, select.selectedOptions[0].textContent];
    };
    expect(chosen(1)).toEqual(['5', 'Keyboard']); // the keyboard is the master list's KEYBD type
    expect(chosen(2)).toEqual(['6', 'Mouse']);
    expect(chosen(3)).toEqual(['', 'Choose…']);
    expect(screen.getByText('Unit 3: Choose the asset type.')).toBeInTheDocument();

    await user.selectOptions(screen.getByLabelText('Unit 3 asset type'), '6');
    await user.click(screen.getByRole('button', { name: 'Save corrections' }));
    await waitFor(() => expect(notify).toHaveBeenCalledWith('Corrections saved and checked again.'));
    // the calls of earlier tests are still recorded: take the latest save
    const put = [...mockedApi.mock.calls].reverse().find(([, options]) => (options as RequestInit | undefined)?.method === 'PUT');
    const sent = JSON.parse(String((put![1] as RequestInit).body));
    expect(sent.items.map((i: { asset_type_id: number | null }) => i.asset_type_id)).toEqual([5, 6, 6]);
  });

  it('shows an invoice that was already registered, or to someone without write access, read-only', async () => {
    auth.write = false;
    await show(invoice());
    for (const label of ['Invoice number', 'PO number', 'CGST', 'SGST', 'IGST', 'Invoice total', 'Currency', 'Due date']) {
      expect(field(label), label).toBeDisabled();
    }
    expect(screen.queryByRole('button', { name: 'Save corrections' })).toBeNull();
  });
});
