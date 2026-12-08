import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { api } from '../api/client';
import type { AssetType } from '../types';
import Reports from './Reports';

vi.mock('../api/client', () => ({
  api: vi.fn(),
}));

const mockedApi = vi.mocked(api);

const types: AssetType[] = [
  { id: 1, code: 'ADAPTER', name: 'Adapter' },
  { id: 2, code: 'SPEAKER', name: 'Blue Speaker' },
  { id: 3, code: 'CAMERA', name: 'Camera', track_lifecycle: false },
  { id: 4, code: 'CART', name: 'Cartridges 2 Pack' },
  { id: 5, code: 'CHARGE', name: 'Charge' },
  { id: 6, code: 'LAPTOP', name: 'Laptop', track_lifecycle: true },
  { id: 7, code: 'MONITOR', name: 'monitor', track_lifecycle: true },
  { id: 8, code: 'MOUSE', name: 'mouse', track_lifecycle: false },
  { id: 9, code: 'PRINTER', name: 'Printer', track_lifecycle: false },
];

const rows = [
  {
    asset_code: 'AST-LAP-00001',
    asset_type: 'Laptop',
    brand: 'Dell',
    model: 'Latitude',
    ram: '16 GB DDR5',
    ssd: '512 GB SSD',
    generation: '13th Gen',
    serial_number: 'SN-LAP',
    purchase_date: '01 Jan 2024',
    purchase_cost: '50000',
    current_value: '40000',
    status: 'AVAILABLE',
    health: 'Healthy',
    employee: 'Asha',
    spec_details: {
      processor: 'Intel Core i7',
      ram: '16 GB',
      ram_type: 'DDR5',
      storage: '512 GB',
      storage_type: 'SSD',
      generation: '13th Gen',
    },
  },
  {
    asset_code: 'AST-CAM-00002',
    asset_type: 'Camera',
    brand: 'Logitech',
    model: 'C920',
    ram: '',
    ssd: '',
    generation: '',
    serial_number: 'SN-CAM',
    status: 'ASSIGNED',
    health: 'Healthy',
    employee: 'Ravi',
    spec_details: { camera_type: 'Webcam', resolution: '1080p', connection_type: 'USB' },
  },
  {
    asset_code: 'AST-PRN-00003',
    asset_type: 'Printer',
    brand: 'HP',
    model: 'LaserJet',
    ram: '',
    ssd: '',
    generation: '',
    serial_number: 'SN-PRN',
    status: 'AVAILABLE',
    health: 'Healthy',
    employee: '',
    spec_details: {
      print_type: 'Laser',
      color_mode: 'Monochrome',
      paper_size: 'A4',
      connection_type: 'Ethernet',
    },
  },
];

function mockApi() {
  mockedApi.mockImplementation((path: string) => {
    if (path === '/api/assets/types') return Promise.resolve(types);
    if (path.startsWith('/api/reports/complete-assets')) return Promise.resolve(rows);
    if (path.startsWith('/api/reports/')) return Promise.resolve([]);
    return Promise.reject(new Error(`unexpected ${path}`));
  });
}

describe('Reports type filter', () => {
  beforeEach(() => {
    vi.unstubAllGlobals();
    mockedApi.mockReset();
    mockApi();
  });

  it('places the searchable type menu between search and status and filters rows', async () => {
    const user = userEvent.setup();
    render(<Reports />);

    expect(await screen.findByText('AST-LAP-00001')).toBeInTheDocument();
    expect(screen.getByText('AST-CAM-00002')).toBeInTheDocument();
    expect(screen.getByText('AST-PRN-00003')).toBeInTheDocument();
    expect(screen.getByRole('columnheader', { name: 'RAM' })).toBeInTheDocument();
    expect(screen.getByRole('columnheader', { name: 'SSD' })).toBeInTheDocument();
    expect(screen.getByRole('columnheader', { name: 'Generation' })).toBeInTheDocument();
    expect(screen.getByRole('columnheader', { name: 'purchase date' })).toBeInTheDocument();
    expect(screen.getByRole('columnheader', { name: 'health' })).toBeInTheDocument();
    const laptopRow = screen.getByText('AST-LAP-00001').closest('tr');
    const printerRow = screen.getByText('AST-PRN-00003').closest('tr');
    expect(laptopRow).not.toBeNull();
    expect(printerRow).not.toBeNull();
    expect(within(laptopRow as HTMLElement).getByText('Healthy')).toBeInTheDocument();
    expect(within(printerRow as HTMLElement).queryByText('Healthy')).not.toBeInTheDocument();
    expect(screen.queryByRole('columnheader', { name: 'Printer type' })).not.toBeInTheDocument();
    expect(screen.queryByRole('columnheader', { name: /spec details/i })).not.toBeInTheDocument();

    const form = document.querySelector('form.toolbar.filters');
    expect(form).not.toBeNull();
    const controls = [...form!.querySelectorAll('input, button')].map((node) =>
      node.getAttribute('aria-label') || node.textContent?.trim(),
    );
    const searchAt = controls.indexOf('Search this report');
    const typeAt = controls.findIndex((label) => label?.startsWith('Type'));
    const statusAt = controls.findIndex((label) => label?.startsWith('Status'));
    expect(searchAt).toBeGreaterThanOrEqual(0);
    expect(typeAt).toBeGreaterThan(searchAt);
    expect(statusAt).toBeGreaterThan(typeAt);
    expect(screen.queryByRole('button', { name: 'Period' })).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Type' }));
    const list = screen.getByRole('listbox', { name: 'Type' });
    expect(within(list).getByPlaceholderText('Type to search')).toBeInTheDocument();
    expect(within(list).getByRole('option', { name: 'All' })).toBeInTheDocument();
    expect(within(list).getByRole('option', { name: 'Camera' })).toBeInTheDocument();
    expect(within(list).getByRole('option', { name: 'Cartridges 2 Pack' })).toBeInTheDocument();

    await user.click(within(list).getByRole('option', { name: 'Laptop' }));

    await waitFor(() => {
      expect(screen.getByText('AST-LAP-00001')).toBeInTheDocument();
      expect(screen.queryByText('AST-CAM-00002')).not.toBeInTheDocument();
    });
    expect(screen.getByText(/Showing 1 of 3 rows/)).toHaveTextContent('Laptop');
    expect(screen.getByRole('columnheader', { name: 'health' })).toBeInTheDocument();
    expect(screen.getByRole('columnheader', { name: 'Processor' })).toBeInTheDocument();
    expect(screen.getByRole('columnheader', { name: 'RAM type' })).toBeInTheDocument();
    expect(screen.getByRole('columnheader', { name: 'Adapter brand' })).toBeInTheDocument();
    expect(screen.queryByRole('columnheader', { name: 'SSD' })).not.toBeInTheDocument();
    expect(screen.queryByRole('columnheader', { name: 'purchase date' })).not.toBeInTheDocument();
  });

  it('shows printer columns instead of memory columns when Printer is selected', async () => {
    const user = userEvent.setup();
    render(<Reports />);

    expect(await screen.findByRole('columnheader', { name: 'RAM' })).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Type' }));
    await user.click(within(screen.getByRole('listbox', { name: 'Type' })).getByRole('option', { name: 'Printer' }));

    await waitFor(() => {
      expect(screen.getByText('AST-PRN-00003')).toBeInTheDocument();
      expect(screen.queryByText('AST-LAP-00001')).not.toBeInTheDocument();
    });
    expect(screen.getByRole('columnheader', { name: 'Printer type' })).toBeInTheDocument();
    expect(screen.getByRole('columnheader', { name: 'Color' })).toBeInTheDocument();
    expect(screen.getByRole('columnheader', { name: 'Paper size' })).toBeInTheDocument();
    expect(screen.getByRole('columnheader', { name: 'Connection' })).toBeInTheDocument();
    expect(screen.getByText('Laser')).toBeInTheDocument();
    expect(screen.getByText('Monochrome')).toBeInTheDocument();
    expect(screen.queryByRole('columnheader', { name: 'RAM' })).not.toBeInTheDocument();
    expect(screen.queryByRole('columnheader', { name: 'SSD' })).not.toBeInTheDocument();
    expect(screen.queryByRole('columnheader', { name: 'Generation' })).not.toBeInTheDocument();
    expect(screen.queryByRole('columnheader', { name: 'purchase date' })).not.toBeInTheDocument();
    expect(screen.queryByRole('columnheader', { name: 'purchase cost' })).not.toBeInTheDocument();
    expect(screen.queryByRole('columnheader', { name: 'current value' })).not.toBeInTheDocument();
    expect(screen.queryByRole('columnheader', { name: 'health' })).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Type' }));
    await user.click(within(screen.getByRole('listbox', { name: 'Type' })).getByRole('option', { name: 'All' }));

    await waitFor(() => {
      expect(screen.getByText('AST-LAP-00001')).toBeInTheDocument();
      expect(screen.getByText('AST-PRN-00003')).toBeInTheDocument();
    });
    expect(screen.getByRole('columnheader', { name: 'RAM' })).toBeInTheDocument();
    expect(screen.getByRole('columnheader', { name: 'health' })).toBeInTheDocument();
    expect(screen.getByRole('columnheader', { name: 'purchase date' })).toBeInTheDocument();
    expect(screen.getByText('16 GB DDR5')).toBeInTheDocument();
    expect(screen.queryByRole('columnheader', { name: 'Printer type' })).not.toBeInTheDocument();
    expect(screen.queryByText('Laser')).not.toBeInTheDocument();
  });

  it('uses the form fields for other types and leaves dates out', async () => {
    const user = userEvent.setup();
    render(<Reports />);

    expect(await screen.findByRole('columnheader', { name: 'purchase date' })).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Type' }));
    await user.click(within(screen.getByRole('listbox', { name: 'Type' })).getByRole('option', { name: 'Camera' }));
    await waitFor(() => expect(screen.getByText('Webcam')).toBeInTheDocument());
    expect(screen.getByRole('columnheader', { name: 'Camera type' })).toBeInTheDocument();
    expect(screen.getByRole('columnheader', { name: 'Resolution' })).toBeInTheDocument();
    expect(screen.getByRole('columnheader', { name: 'Storage' })).toBeInTheDocument();
    expect(screen.queryByRole('columnheader', { name: 'RAM' })).not.toBeInTheDocument();
    expect(screen.queryByRole('columnheader', { name: 'purchase date' })).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Type' }));
    await user.click(within(screen.getByRole('listbox', { name: 'Type' })).getByRole('option', { name: 'Mouse' }));
    expect(screen.getByRole('columnheader', { name: 'Connection type' })).toBeInTheDocument();
    expect(screen.queryByRole('columnheader', { name: 'Camera type' })).not.toBeInTheDocument();
    expect(screen.queryByRole('columnheader', { name: 'RAM' })).not.toBeInTheDocument();
    expect(screen.queryByRole('columnheader', { name: 'purchase date' })).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Type' }));
    await user.click(
      within(screen.getByRole('listbox', { name: 'Type' })).getByRole('option', { name: 'Cartridges 2 Pack' }),
    );
    expect(screen.queryByRole('columnheader', { name: 'Connection type' })).not.toBeInTheDocument();
    expect(screen.queryByRole('columnheader', { name: 'RAM' })).not.toBeInTheDocument();
    expect(screen.queryByRole('columnheader', { name: 'purchase date' })).not.toBeInTheDocument();
    expect(screen.getByText('No rows found.')).toBeInTheDocument();
  });

  it('downloads excel and pdf for the type, status, and search on screen', async () => {
    const user = userEvent.setup();
    vi.stubGlobal('URL', {
      ...URL,
      createObjectURL: vi.fn(() => 'blob:report'),
      revokeObjectURL: vi.fn(),
    });
    mockedApi.mockImplementation((path: string) => {
      if (path === '/api/assets/types') return Promise.resolve(types);
      if (path.includes('format=')) return Promise.resolve(new Blob(['report']));
      if (path.startsWith('/api/reports/complete-assets')) return Promise.resolve(rows);
      return Promise.reject(new Error(`unexpected ${path}`));
    });

    render(<Reports />);
    expect(await screen.findByText('AST-LAP-00001')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Type' }));
    await user.click(within(screen.getByRole('listbox', { name: 'Type' })).getByRole('option', { name: 'Laptop' }));
    await user.click(screen.getByRole('button', { name: 'Status' }));
    await user.click(within(screen.getByRole('listbox', { name: 'Status' })).getByRole('option', { name: 'AVAILABLE' }));
    await user.type(screen.getByRole('textbox', { name: 'Search this report' }), 'Dell');

    await user.click(screen.getByRole('button', { name: 'Download' }));
    expect(screen.getByRole('heading', { name: 'Download report' })).toBeInTheDocument();
    expect(screen.getByText(/Laptop, AVAILABLE, matching “Dell”/)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Excel' }));

    await waitFor(() => {
      const calls = mockedApi.mock.calls.map((call) => String(call[0]));
      expect(
        calls.some(
          (path) =>
            path.includes('format=xlsx') &&
            path.includes('asset_type=Laptop') &&
            path.includes('status=AVAILABLE') &&
            path.includes('q=Dell'),
        ),
      ).toBe(true);
    });

    await user.click(screen.getByRole('button', { name: 'Download' }));
    await user.click(screen.getByRole('button', { name: 'PDF' }));
    await waitFor(() => {
      const calls = mockedApi.mock.calls.map((call) => String(call[0]));
      expect(calls.some((path) => path.includes('format=pdf') && path.includes('asset_type=Laptop'))).toBe(true);
    });
  });
});
