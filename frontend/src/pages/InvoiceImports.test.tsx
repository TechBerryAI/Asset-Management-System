import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { api } from '../api/client';
import InvoiceImports from './InvoiceImports';

vi.mock('../api/client', () => ({ api: vi.fn() }));
vi.mock('../notice/NoticeContext', () => ({ useNotice: () => ({ notify: vi.fn() }) }));

const rights = vi.hoisted(() => ({ invoices: true, assets: true }));
vi.mock('../auth/AuthContext', () => ({
  useAuth: () => ({
    canRead: () => true,
    canWrite: (module: string) => (module === 'invoices' ? rights.invoices : module === 'assets' ? rights.assets : false),
  }),
}));

async function show() {
  vi.mocked(api).mockResolvedValue([] as never);
  render(
    <MemoryRouter>
      <InvoiceImports />
    </MemoryRouter>,
  );
  await screen.findByText('No invoices uploaded yet.');
}

describe('InvoiceImports upload', () => {
  beforeEach(() => {
    rights.invoices = true;
    rights.assets = true;
  });

  it('lets someone who can import invoices and add assets do both', async () => {
    await show();
    expect(screen.getByLabelText('Upload invoice PDF')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Add asset from a bill' })).toHaveAttribute('href', '/assets/new');
  });

  it('lets someone who can only import invoices upload one', async () => {
    rights.assets = false;
    await show();
    expect(screen.getByLabelText('Upload invoice PDF')).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'Add asset from a bill' })).toBeNull();
  });

  it('offers no upload to someone who can only read invoices', async () => {
    rights.invoices = false;
    rights.assets = false;
    await show();
    expect(screen.queryByLabelText('Upload invoice PDF')).toBeNull();
    expect(screen.queryByRole('link', { name: 'Add asset from a bill' })).toBeNull();
  });
});
