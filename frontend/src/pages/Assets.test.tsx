import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { api } from '../api/client';
import type { AssetListItem, AssetType } from '../types';
import Assets from './Assets';

vi.mock('../api/client', () => ({
  api: vi.fn(),
}));

vi.mock('../auth/AuthContext', () => ({
  useAuth: () => ({
    canRead: () => true,
    canWrite: () => true,
  }),
}));

const mockedApi = vi.mocked(api);

function item(overrides: Partial<AssetListItem> = {}): AssetListItem {
  return {
    id: 1,
    asset_code: 'AST-LAP-00001',
    asset_type_code: 'LAPTOP',
    asset_type_name: 'Laptop',
    brand: 'Dell',
    model: 'Latitude 5440',
    serial_number: 'SN-1',
    vendor_name: null,
    status: 'AVAILABLE',
    condition: 'Fair',
    location: null,
    purchase_date: null,
    warranty_status: 'NONE',
    current_employee_name: null,
    current_employee_code: null,
    health_status: 'HEALTHY',
    health_reason: null,
    ...overrides,
  };
}

const types: AssetType[] = [
  { id: 3, code: 'VGA', name: 'VGA CABLE', useful_life_years: null, track_lifecycle: false, asset_count: 0 },
  { id: 4, code: 'LAPTOP', name: 'Laptop', useful_life_years: '5.00', track_lifecycle: true, asset_count: 2 },
];

const assetPaths: string[] = [];

function mockApi(rows: AssetListItem[]) {
  assetPaths.length = 0;
  mockedApi.mockImplementation((path: string) => {
    if (path === '/api/assets/types') return Promise.resolve(types);
    if (path.startsWith('/api/assets?')) {
      assetPaths.push(path);
      return Promise.resolve(rows);
    }
    if (path.startsWith('/api/assets/types/')) return Promise.resolve({});
    if (/^\/api\/assets\/\d+$/.test(path)) return Promise.resolve(undefined);
    return Promise.reject(new Error(`unexpected ${path}`));
  });
}

function renderAt(url: string) {
  return render(
    <MemoryRouter initialEntries={[url]}>
      <Routes>
        <Route path="/assets" element={<Assets />} />
      </Routes>
    </MemoryRouter>,
  );
}

describe('Assets page health', () => {
  beforeEach(() => {
    mockedApi.mockReset();
  });

  it('shows a health badge with the first reason as a tooltip', async () => {
    mockApi([
      item(),
      item({
        id: 2,
        asset_code: 'AST-LAP-00002',
        serial_number: 'SN-2',
        health_status: 'CRITICAL',
        health_reason: 'Asset is marked Obsolete',
      }),
    ]);

    renderAt('/assets');

    const table = await screen.findByRole('table');
    expect(within(table).getByRole('columnheader', { name: 'Health' })).toBeInTheDocument();
    const critical = await within(table).findByText('Critical');
    expect(critical).toHaveClass('badge-red');
    expect(critical.closest('td')).toHaveAttribute('title', 'Asset is marked Obsolete');
    expect(within(table).getByText('Healthy')).toHaveClass('badge-green');
  });

  it('applies the health filter from the URL to the request', async () => {
    mockApi([item({ health_status: 'ATTENTION' })]);

    renderAt('/assets?health=ATTENTION');

    await waitFor(() => expect(assetPaths.some((path) => path.includes('health=ATTENTION'))).toBe(true));
  });

  it('asks only for assets without a serial when the Serial filter is set', async () => {
    mockApi([item({ serial_number: null })]);

    renderAt('/assets?serial=missing');

    await waitFor(() => expect(assetPaths.some((path) => path.includes('no_serial=true'))).toBe(true));
  });

  it('has no Vendor filter and does not load the vendor list', async () => {
    mockApi([item()]);

    renderAt('/assets');

    expect(await screen.findByText('AST-LAP-00001')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Type' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Vendor' })).not.toBeInTheDocument();
    expect(mockedApi).not.toHaveBeenCalledWith('/api/vendors');
    expect(assetPaths.every((path) => !path.includes('vendor_id'))).toBe(true);
  });

  it('lists and searches an asset whose serial is not recorded yet', async () => {
    const user = userEvent.setup();
    mockApi([
      item({ id: 2, asset_code: 'AST-MOUSE-00001', brand: 'Not recorded', model: 'Not recorded', serial_number: null }),
    ]);

    renderAt('/assets');

    expect(await screen.findByText('AST-MOUSE-00001')).toBeInTheDocument();
    expect(assetPaths.every((path) => !path.includes('no_serial'))).toBe(true);
    const search = screen.getByRole('textbox', { name: /Search asset ID/ });
    await user.type(search, 'mouse');
    expect(screen.getByText('AST-MOUSE-00001')).toBeInTheDocument();
    await user.clear(search);
    await user.type(search, 'xyz');
    expect(screen.getByText('No assets found.')).toBeInTheDocument();
  });

  it('hides the edit action for a lost asset', async () => {
    mockApi([item({ status: 'LOST', health_status: 'OUT_OF_SERVICE', can_delete: false })]);

    renderAt('/assets');

    expect(await screen.findByText('Out of service')).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'Edit AST-LAP-00001' })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Delete AST-LAP-00001' })).toBeDisabled();
  });

  it('switches lifecycle tracking for a type from Manage types', async () => {
    const user = userEvent.setup();
    mockApi([item()]);

    renderAt('/assets');
    await user.click(await screen.findByRole('button', { name: 'Manage types' }));

    const vga = screen.getByRole('checkbox', { name: 'Track lifecycle for VGA Cable' });
    const laptop = screen.getByRole('checkbox', { name: 'Track lifecycle for Laptop' });
    expect(vga).not.toBeChecked();
    expect(laptop).toBeChecked();

    await user.click(vga);

    await waitFor(() =>
      expect(mockedApi).toHaveBeenCalledWith('/api/assets/types/3', {
        method: 'PATCH',
        body: JSON.stringify({ track_lifecycle: true }),
      }),
    );
  });
});

describe('Assets page delete', () => {
  beforeEach(() => {
    mockedApi.mockReset();
  });

  it('disables delete for a used asset and explains why', async () => {
    mockApi([item({ can_delete: false })]);

    renderAt('/assets');

    const button = await screen.findByRole('button', { name: 'Delete AST-LAP-00001' });
    expect(button).toBeDisabled();
    expect(button).toHaveAttribute('title', expect.stringContaining('use Dispose asset to retire it'));
  });

  it('asks in an app dialog before deleting an unused asset', async () => {
    const user = userEvent.setup();
    const confirmSpy = vi.spyOn(window, 'confirm');
    mockApi([item({ can_delete: true })]);

    renderAt('/assets');
    await user.click(await screen.findByRole('button', { name: 'Delete AST-LAP-00001' }));

    const dialog = screen.getByRole('dialog', { name: 'Delete asset' });
    expect(within(dialog).getByText('AST-LAP-00001')).toBeInTheDocument();
    expect(confirmSpy).not.toHaveBeenCalled();

    expect(within(dialog).getByRole('button', { name: 'Delete' })).toBeDisabled();
    await user.type(within(dialog).getByRole('textbox'), 'Duplicate entry');
    await user.click(within(dialog).getByRole('button', { name: 'Delete' }));

    await waitFor(() =>
      expect(mockedApi).toHaveBeenCalledWith('/api/assets/1?reason=Duplicate%20entry', { method: 'DELETE' }),
    );
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    confirmSpy.mockRestore();
  });

  it('keeps delete available when the server does not say either way', async () => {
    mockApi([item()]);

    renderAt('/assets');

    expect(await screen.findByRole('button', { name: 'Delete AST-LAP-00001' })).toBeEnabled();
  });

  it('cancelling the dialog deletes nothing', async () => {
    const user = userEvent.setup();
    mockApi([item({ can_delete: true })]);

    renderAt('/assets');
    await user.click(await screen.findByRole('button', { name: 'Delete AST-LAP-00001' }));
    await user.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Cancel' }));

    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(mockedApi).not.toHaveBeenCalledWith('/api/assets/1', { method: 'DELETE' });
  });
});

describe('Assets page type removal', () => {
  beforeEach(() => {
    mockedApi.mockReset();
  });

  it('confirms in an app dialog shown above Manage types before removing a type', async () => {
    const user = userEvent.setup();
    const confirmSpy = vi.spyOn(window, 'confirm');
    mockApi([item()]);

    renderAt('/assets');
    await user.click(await screen.findByRole('button', { name: 'Manage types' }));
    await user.click(screen.getByRole('button', { name: 'Remove' }));

    const dialog = screen.getByRole('dialog', { name: 'Remove asset type' });
    expect(dialog).toHaveTextContent('VGA Cable');
    expect(confirmSpy).not.toHaveBeenCalled();
    // The confirmation comes after the Manage types window, so it is drawn on top of it.
    const backdrops = document.querySelectorAll('.modal-backdrop');
    expect(backdrops[backdrops.length - 1]).toContainElement(dialog);

    await user.click(within(dialog).getByRole('button', { name: 'Remove type' }));

    await waitFor(() =>
      expect(mockedApi).toHaveBeenCalledWith('/api/assets/types/3', { method: 'DELETE' }),
    );
    await waitFor(() => expect(screen.queryByRole('dialog', { name: 'Remove asset type' })).not.toBeInTheDocument());
    confirmSpy.mockRestore();
  });

  it('keeps the type when the removal is cancelled', async () => {
    const user = userEvent.setup();
    mockApi([item()]);

    renderAt('/assets');
    await user.click(await screen.findByRole('button', { name: 'Manage types' }));
    await user.click(screen.getByRole('button', { name: 'Remove' }));
    await user.click(within(screen.getByRole('dialog', { name: 'Remove asset type' })).getByRole('button', { name: 'Cancel' }));

    expect(screen.queryByRole('dialog', { name: 'Remove asset type' })).not.toBeInTheDocument();
    expect(mockedApi).not.toHaveBeenCalledWith('/api/assets/types/3', { method: 'DELETE' });
  });
});
