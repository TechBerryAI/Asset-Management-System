import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { api, downloadFile } from '../api/client';
import type { AuditRecord } from '../types';
import AuditLog from './AuditLog';

vi.mock('../api/client', () => ({
  api: vi.fn(),
  downloadFile: vi.fn(),
}));

vi.mock('../auth/AuthContext', () => ({
  useAuth: () => ({
    canRead: () => true,
    canWrite: () => false,
  }),
}));

const mockedApi = vi.mocked(api);
const mockedDownload = vi.mocked(downloadFile);

const record: AuditRecord = {
  id: 41,
  created_at: '2026-12-09T08:30:00Z',
  entity_type: 'asset',
  entity_id: 7,
  asset_id: 7,
  asset_code: null,
  action: 'UPDATED',
  summary: 'Updated notes',
  reason: 'Moved to shelf B',
  changes: [{ entity: 'asset', id: 7, field: 'notes', old: 'Shelf A', new: 'Shelf B' }],
  details: { processed_by: 'system', smtp_password: 'hunter2' },
  actor_name: 'Admin User',
  actor_email: 'admin@test.com',
  source: 'web',
  reference_no: 'AM-AST-00007',
  file_ids: [14],
};

function page(items: AuditRecord[], total = items.length, offset = 0) {
  return { items, total, limit: 50, offset };
}

function installApi(options?: { fail?: boolean; total?: number }) {
  mockedApi.mockImplementation((path: string) => {
    if (path.startsWith('/api/audit-logs/facets')) {
      return Promise.resolve({ actions: ['UPDATED'], entity_types: ['asset'], sources: ['web'] });
    }
    if (options?.fail) return Promise.reject(new Error('Audit service unavailable'));
    const params = new URLSearchParams(path.split('?')[1] ?? '');
    if (params.get('q') === 'missing') return Promise.resolve(page([]));
    const offset = Number(params.get('offset') || 0);
    const total = options?.total ?? 1;
    return Promise.resolve(page(total === 0 ? [] : [record], total, offset));
  });
}

function renderLog() {
  return render(
    <MemoryRouter>
      <AuditLog />
    </MemoryRouter>,
  );
}

describe('Audit log page', () => {
  beforeEach(() => {
    mockedApi.mockReset();
    mockedDownload.mockReset();
    mockedDownload.mockResolvedValue(undefined);
  });

  it('shows the export limit and a record once the log loads', async () => {
    let release: (value: unknown) => void = () => undefined;
    mockedApi.mockImplementation((path: string) => {
      if (path.startsWith('/api/audit-logs/facets')) {
        return Promise.resolve({ actions: [], entity_types: [], sources: [] });
      }
      return new Promise((resolve) => {
        release = resolve;
      });
    });
    renderLog();
    expect(screen.getByText('Loading…')).toBeInTheDocument();
    expect(screen.getByText(/Every change to assets and related records/)).toBeInTheDocument();
    release(page([record]));
    expect(await screen.findByText('Updated notes')).toBeInTheDocument();
    expect(screen.getByText('Moved to shelf B')).toBeInTheDocument();
    expect(screen.getByText('Admin User')).toBeInTheDocument();
    expect(screen.getByText('Web')).toBeInTheDocument();
    expect(screen.getByText('1 found')).toBeInTheDocument();
  });

  it('filters, clears, and pages the server results', async () => {
    installApi({ total: 120 });
    const user = userEvent.setup();
    renderLog();
    expect(await screen.findByText('Updated notes')).toBeInTheDocument();

    await user.type(screen.getByPlaceholderText('Summary, reason or reference'), 'laptop');
    await user.click(screen.getByRole('button', { name: 'Apply' }));
    await waitFor(() => {
      expect(mockedApi.mock.calls.some(([path]) => String(path).includes('q=laptop'))).toBe(true);
    });

    await user.clear(screen.getByPlaceholderText('Summary, reason or reference'));
    await user.click(screen.getByRole('button', { name: 'Clear' }));
    await waitFor(() => {
      const listCalls = mockedApi.mock.calls
        .map(([path]) => String(path))
        .filter((path) => path.startsWith('/api/audit-logs?'));
      expect(listCalls.at(-1)).not.toContain('q=');
    });

    await user.click(screen.getByRole('button', { name: 'Next' }));
    await waitFor(() => {
      expect(mockedApi.mock.calls.some(([path]) => String(path).includes('offset=50'))).toBe(true);
    });
    expect(screen.getByText(/of 120/)).toBeInTheDocument();
  });

  it('shows an empty result and a load error', async () => {
    installApi();
    const user = userEvent.setup();
    renderLog();
    await screen.findByText('Updated notes');
    await user.type(screen.getByPlaceholderText('Summary, reason or reference'), 'missing');
    await user.click(screen.getByRole('button', { name: 'Apply' }));
    expect(await screen.findByText('No records match these filters.')).toBeInTheDocument();

    mockedApi.mockImplementation((path: string) => {
      if (String(path).startsWith('/api/audit-logs/facets')) {
        return Promise.resolve({ actions: [], entity_types: [], sources: [] });
      }
      return Promise.reject(new Error('Audit service unavailable'));
    });
    await user.click(screen.getByRole('button', { name: 'Clear' }));
    expect(await screen.findByText('Audit service unavailable')).toBeInTheDocument();
  });

  it('expands old and new values, stored details, and file references', async () => {
    installApi();
    const user = userEvent.setup();
    renderLog();
    await user.click(await screen.findByRole('button', { name: 'UPDATED' }));
    expect(screen.getByText('Shelf A')).toBeInTheDocument();
    expect(screen.getByText('Shelf B')).toBeInTheDocument();
    expect(screen.getByText('processed by')).toBeInTheDocument();
    expect(screen.getByText('system')).toBeInTheDocument();
    expect(screen.getByText('[hidden]')).toBeInTheDocument();
    expect(screen.queryByText('hunter2')).not.toBeInTheDocument();
    expect(screen.getByText(/Files #14/)).toBeInTheDocument();
    expect(screen.getByText(/Signed in as admin@test.com/)).toBeInTheDocument();
  });

  it('exports the filtered log and shows an export failure', async () => {
    installApi();
    const user = userEvent.setup();
    renderLog();
    await screen.findByText('Updated notes');
    await user.type(screen.getByPlaceholderText('Summary, reason or reference'), 'laptop');
    await user.click(screen.getByRole('button', { name: 'Apply' }));
    await user.click(screen.getByRole('button', { name: 'Export to Excel' }));
    await waitFor(() => {
      expect(mockedDownload).toHaveBeenCalledWith(expect.stringContaining('q=laptop'), 'audit-log.xlsx');
    });

    mockedDownload.mockRejectedValueOnce(new Error('Export failed'));
    await user.click(screen.getByRole('button', { name: 'Export to Excel' }));
    expect(await screen.findByText('Export failed')).toBeInTheDocument();
  });
});
