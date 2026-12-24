import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { api } from '../api/client';
import type { AssetListItem, Assignment, Employee } from '../types';
import Assignments from './Assignments';

vi.mock('../api/client', () => ({
  api: vi.fn(),
}));

const auth = vi.hoisted(() => ({ canHandlePhotoEvidence: false }));
vi.mock('../auth/AuthContext', () => ({
  useAuth: () => ({
    canRead: () => true,
    canWrite: () => true,
    canHandlePhotoEvidence: auth.canHandlePhotoEvidence,
  }),
}));

const mockedApi = vi.mocked(api);

const laptop: AssetListItem = {
  id: 323,
  asset_code: 'AST-LAPTOP-00104',
  asset_type_code: 'LAPTOP',
  asset_type_name: 'Laptop',
  brand: 'Apple',
  model: 'MacBook Air M1',
  serial_number: 'SN-323',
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
};

const employee: Employee = {
  id: 9,
  employee_code: 'TB1001',
  name: 'Unmesh Tari',
  email: 'unmesh@example.com',
  department: 'IT',
  designation: 'Engineer',
  location: 'Mumbai',
  joining_date: null,
  status: 'Active',
};

const created: Assignment = {
  id: 1,
  assignment_code: 'ASN-00001',
  asset_id: 323,
  asset_code: 'AST-LAPTOP-00104',
  asset_type_name: 'Laptop',
  brand: 'Apple',
  model: 'MacBook Air M1',
  assignment_kind: 'employee',
  employee_id: 9,
  employee_code: 'TB1001',
  employee_name: 'Unmesh Tari',
  assigned_date: '2026-12-23',
  returned_date: null,
  assigned_by: 'Admin',
  condition: 'Fair',
  remarks: null,
  is_current: true,
};

const issueRule = {
  stage: 'ISSUE',
  label: 'Issue to employee',
  required: true,
  min_photos: 1,
  applies: true,
};

function mockAssign(assigned: (body: unknown) => void = vi.fn()) {
  mockedApi.mockImplementation((path: string, init?: RequestInit) => {
    if (path === '/api/assignments' && !init?.method) return Promise.resolve([]);
    if (path === '/api/assets?status=AVAILABLE') return Promise.resolve([laptop]);
    if (path === '/api/employees?status=Active') return Promise.resolve([employee]);
    if (path.startsWith('/api/inspections/template')) {
      return Promise.resolve({
        asset_id: 323,
        asset_code: 'AST-LAPTOP-00104',
        kind: 'computer',
        rule: issueRule,
        checklist: [],
        check_values: [],
        overall_conditions: ['Good', 'Damaged', 'Beyond repair'],
        photo_slots: ['Front', 'Back', 'Screen on'],
        previous_inspection_id: null,
      });
    }
    if (path === '/api/assignments' && init?.method === 'POST') {
      assigned(JSON.parse(String(init.body)));
      return Promise.resolve(created);
    }
    return Promise.reject(new Error(`unexpected ${path}`));
  });
  return assigned;
}

function renderPage() {
  return render(
    <MemoryRouter initialEntries={['/assignments?asset_id=323']}>
      <Assignments />
    </MemoryRouter>,
  );
}

async function fillAssignment(user: ReturnType<typeof userEvent.setup>) {
  await screen.findByLabelText('Available asset');
  await user.selectOptions(screen.getByLabelText('Employee'), '9');
}

describe('Assignments photo evidence', () => {
  beforeEach(() => {
    mockedApi.mockReset();
    auth.canHandlePhotoEvidence = false;
  });

  it('is not shown to someone who cannot handle photo evidence', async () => {
    const user = userEvent.setup();
    const assigned = mockAssign();
    renderPage();

    await fillAssignment(user);
    expect(screen.queryByText(/Photo proof/)).not.toBeInTheDocument();
    expect(mockedApi.mock.calls.some(([path]) => String(path).startsWith('/api/inspections'))).toBe(false);

    await user.click(screen.getByRole('button', { name: 'Assign' }));
    expect(assigned).toHaveBeenCalledWith(
      expect.objectContaining({ asset_id: 323, employee_id: 9, inspection_id: null, photo_override_reason: null }),
    );
  });

  it('shows an Admin the photo section, and refuses to save without the required photos', async () => {
    auth.canHandlePhotoEvidence = true;
    const user = userEvent.setup();
    const assigned = mockAssign();
    renderPage();

    await fillAssignment(user);
    expect(await screen.findByText(/Required: upload at least 1 photo/)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Assign' }));

    expect(await screen.findByText(/Issue to employee needs at least 1 photo\(s\); 0 added/)).toBeInTheDocument();
    expect(assigned).not.toHaveBeenCalled();
    expect(mockedApi.mock.calls.some(([path, init]) => path === '/api/inspections' && (init as RequestInit)?.method === 'POST')).toBe(
      false,
    );
  });

  it('needs a reason to override, then records the override with the assignment and uploads no photo', async () => {
    auth.canHandlePhotoEvidence = true;
    const user = userEvent.setup();
    const assigned = mockAssign();
    renderPage();

    await fillAssignment(user);
    await user.click(await screen.findByRole('checkbox', { name: /cannot provide the photos/i }));
    await user.click(screen.getByRole('button', { name: 'Assign' }));
    expect((await screen.findAllByText('Enter the reason the photos cannot be provided.')).length).toBeGreaterThan(0);
    expect(assigned).not.toHaveBeenCalled();

    await user.type(screen.getByRole('textbox', { name: /reason the photos cannot be provided/i }), '  Camera is broken  ');
    await user.click(screen.getByRole('button', { name: 'Assign' }));

    expect(assigned).toHaveBeenCalledWith(
      expect.objectContaining({
        asset_id: 323,
        employee_id: 9,
        inspection_id: null,
        photo_override_reason: 'Camera is broken',
      }),
    );
    expect(mockedApi.mock.calls.some(([path]) => path === '/api/inspections')).toBe(false);
  });
});
