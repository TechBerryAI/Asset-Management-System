import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import SourceInvoice from './SourceInvoice';

const auth = vi.hoisted(() => ({ invoices: true }));

vi.mock('../auth/AuthContext', () => ({
  useAuth: () => ({
    canRead: (module: string) => (module === 'invoices' ? auth.invoices : true),
    canWrite: () => false,
  }),
}));

const invoice = {
  import_id: 12,
  reference_no: 'AM-INV-00012',
  invoice_no: 'QS/2026/0451',
  invoice_date: '2026-11-20',
  vendor_name: 'Quick Systems Pvt Ltd',
};

function renderIt(onView = vi.fn(), onDownload = vi.fn()) {
  render(
    <MemoryRouter>
      <SourceInvoice invoice={invoice} onView={onView} onDownload={onDownload} />
    </MemoryRouter>,
  );
  return { onView, onDownload };
}

describe('SourceInvoice', () => {
  beforeEach(() => {
    auth.invoices = true;
  });

  it('names the invoice and opens the original PDF for people with Invoices access', async () => {
    const user = userEvent.setup();
    const { onView, onDownload } = renderIt();
    expect(screen.getByText('Registered from invoice QS/2026/0451')).toBeInTheDocument();
    expect(screen.getByText('Quick Systems Pvt Ltd · 20/11/2026 · AM-INV-00012')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'View invoice' }));
    await user.click(screen.getByRole('button', { name: 'Download' }));
    expect(onView).toHaveBeenCalledTimes(1);
    expect(onDownload).toHaveBeenCalledTimes(1);
    expect(screen.getByRole('link', { name: 'Open the import' })).toHaveAttribute('href', '/assets/invoices/12');
  });

  it('shows only the reference to people without Invoices access', () => {
    auth.invoices = false;
    renderIt();
    expect(screen.getByText('Registered from invoice QS/2026/0451')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'View invoice' })).toBeNull();
    expect(screen.queryByRole('link', { name: 'Open the import' })).toBeNull();
    expect(screen.getByText('Opening the invoice PDF needs Invoices access.')).toBeInTheDocument();
  });
});
