import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { api } from '../api/client';
import { NoticeProvider } from '../notice/NoticeContext';
import { product, subscription } from '../test/softwareFixtures';
import type { Employee } from '../types';
import SoftwareForm from './SoftwareForm';

vi.mock('../api/client', () => ({ api: vi.fn() }));

const access = vi.hoisted(() => ({ employees: true }));

vi.mock('../auth/AuthContext', () => ({
  useAuth: () => ({
    canRead: (m: string) => (m === 'employees' ? access.employees : true),
    canWrite: () => true,
  }),
}));

const mockedApi = vi.mocked(api);

function employee(id: number, name: string, department: string, status = 'Active'): Employee {
  return {
    id,
    employee_code: `EMP${String(id).padStart(3, '0')}`,
    name,
    email: `${name.toLowerCase().replace(/\s+/g, '.')}@example.com`,
    department,
    designation: 'Engineer',
    location: 'Pune',
    joining_date: null,
    status,
  };
}

const EMPLOYEES: Employee[] = [
  employee(1, 'Asha Rao', 'AIML'),
  employee(2, 'Vikram Shah', 'AIML'),
  employee(3, 'Neha Kulkarni', 'Finance'),
  employee(4, 'Old Hand', 'AIML', 'Inactive'),
];

type Call = { path: string; method: string; body: unknown };

function setupApi({ assignFails = false }: { assignFails?: boolean } = {}) {
  const calls: Call[] = [];
  mockedApi.mockImplementation((path: string, init?: RequestInit) => {
    const method = init?.method ?? 'GET';
    calls.push({ path, method, body: init?.body ? JSON.parse(String(init.body)) : undefined });
    if (path === '/api/employees') return Promise.resolve(EMPLOYEES);
    if (path === '/api/software/products' && method === 'POST') return Promise.resolve({ id: 7, name: 'Claude Team' });
    if (path === '/api/software/products/7/subscriptions' && method === 'POST') return Promise.resolve({ id: 70 });
    if (path === '/api/software/subscriptions/70/assign' && method === 'POST') {
      return assignFails ? Promise.reject(new Error('Not enough seats: 1 purchased, 2 would be in use after this change.')) : Promise.resolve({ id: 700 });
    }
    return Promise.reject(new Error(`unexpected ${method} ${path}`));
  });
  return calls;
}

function Where() {
  return <div data-testid="where">{useLocation().pathname}</div>;
}

function renderNew() {
  return render(
    <NoticeProvider>
      <MemoryRouter initialEntries={['/software/new']}>
        <Routes>
          <Route path="/software/new" element={<SoftwareForm />} />
          <Route path="/software/:id/edit" element={<SoftwareForm />} />
          <Route path="/software/:id" element={<Where />} />
        </Routes>
      </MemoryRouter>
    </NoticeProvider>,
  );
}

async function fillRequired(user: ReturnType<typeof userEvent.setup>, seats: string) {
  await user.type(screen.getByPlaceholderText('e.g. Microsoft 365'), 'Claude Team');
  await user.type(screen.getByPlaceholderText('e.g. Business Premium'), 'Team plan');
  const seatField = screen.getByRole('spinbutton', { name: /Seat count/ });
  await user.clear(seatField);
  if (seats) await user.type(seatField, seats);
}

const posts = (calls: Call[]) => calls.filter((c) => c.method === 'POST');

describe('SoftwareForm assign to', () => {
  beforeEach(() => {
    mockedApi.mockReset();
    access.employees = true;
  });

  it('asks Team or Individual employee before the department', async () => {
    setupApi();
    renderNew();
    const group = await screen.findByRole('group', { name: 'Assign to' });
    expect(within(group).getByRole('button', { name: 'Team' })).toHaveAttribute('aria-pressed', 'false');
    expect(within(group).getByRole('button', { name: 'Individual employee' })).toBeInTheDocument();
    expect(screen.queryByRole('combobox', { name: 'Team' })).not.toBeInTheDocument();
    expect(screen.queryByRole('combobox', { name: 'Department' })).not.toBeInTheDocument();
  });

  it('assigns the software to the whole team, holding every seat bought', async () => {
    const user = userEvent.setup();
    const calls = setupApi();
    renderNew();
    await user.click(await screen.findByRole('button', { name: 'Team' }));
    await user.selectOptions(screen.getByRole('combobox', { name: 'Team' }), 'AIML');
    // Inactive employees are not counted.
    expect(screen.getByText('Used by the whole AIML team (2 active members).')).toBeInTheDocument();
    await fillRequired(user, '10');
    await user.click(screen.getByRole('button', { name: /^(Save|Add software)/ }));

    await waitFor(() => expect(screen.getByTestId('where')).toHaveTextContent('/software/7'));
    const [productPost, subPost, assignPost] = posts(calls);
    expect(productPost).toMatchObject({ path: '/api/software/products', body: { department: 'AIML' } });
    expect(subPost.path).toBe('/api/software/products/7/subscriptions');
    expect(subPost.body).toMatchObject({ license_model: 'PER_USER', seat_count: 10 });
    expect(assignPost).toEqual({
      path: '/api/software/subscriptions/70/assign',
      method: 'POST',
      body: { target_type: 'DEPARTMENT', department: 'AIML', quantity: 10 },
    });
  });

  it('assigns one employee, chosen from the selected department only', async () => {
    const user = userEvent.setup();
    const calls = setupApi();
    renderNew();
    await user.click(await screen.findByRole('button', { name: 'Individual employee' }));
    const department = screen.getByRole('combobox', { name: 'Department' });
    await user.selectOptions(department, 'Finance');

    const employeeSelect = screen.getByRole('combobox', { name: 'Employee' });
    const names = within(employeeSelect).getAllByRole('option').map((o) => o.textContent);
    expect(names).toEqual(['Select employee', 'Neha Kulkarni (EMP003)']);
    await user.selectOptions(employeeSelect, '3');
    await fillRequired(user, '5');
    await user.click(screen.getByRole('button', { name: /^(Save|Add software)/ }));

    await waitFor(() => expect(posts(calls)).toHaveLength(3));
    expect(posts(calls)[0].body).toMatchObject({ department: 'Finance' });
    expect(posts(calls)[2].body).toEqual({ target_type: 'EMPLOYEE', employee_id: 3 });
  });

  it('clears the chosen employee when the department changes', async () => {
    const user = userEvent.setup();
    setupApi();
    renderNew();
    await user.click(await screen.findByRole('button', { name: 'Individual employee' }));
    await user.selectOptions(screen.getByRole('combobox', { name: 'Department' }), 'Finance');
    await user.selectOptions(screen.getByRole('combobox', { name: 'Employee' }), '3');
    await user.selectOptions(screen.getByRole('combobox', { name: 'Department' }), 'AIML');
    expect(screen.getByRole('combobox', { name: 'Employee' })).toHaveValue('');
  });

  it('refuses to save until Team or Individual employee is chosen', async () => {
    const user = userEvent.setup();
    const calls = setupApi();
    renderNew();
    await screen.findByRole('group', { name: 'Assign to' });
    await fillRequired(user, '5');
    await user.click(screen.getByRole('button', { name: /^(Save|Add software)/ }));

    expect(await screen.findByText('Choose whether this software is for a team or an individual employee')).toBeInTheDocument();
    expect(posts(calls)).toHaveLength(0);
  });

  it.each([
    ['empty', ''],
    ['zero', '0'],
  ])('refuses a %s seat count before saving anything', async (_label, seats) => {
    const user = userEvent.setup();
    const calls = setupApi();
    renderNew();
    await user.click(await screen.findByRole('button', { name: 'Team' }));
    await user.selectOptions(screen.getByRole('combobox', { name: 'Team' }), 'AIML');
    await fillRequired(user, seats);
    const seatField = screen.getByRole('spinbutton', { name: /Seat count/ });
    expect(seatField).toBeRequired();
    expect(seatField).toHaveAttribute('min', '1');
    // Submit the form directly, as a browser without built-in validation would.
    fireEvent.submit(seatField.closest('form')!);

    expect(await screen.findByText('Enter the seat count (at least 1)')).toBeInTheDocument();
    expect(posts(calls)).toHaveLength(0);
  });

  it('keeps the saved software and says so when the assignment is refused', async () => {
    const user = userEvent.setup();
    const calls = setupApi({ assignFails: true });
    renderNew();
    await user.click(await screen.findByRole('button', { name: 'Individual employee' }));
    await user.selectOptions(screen.getByRole('combobox', { name: 'Department' }), 'AIML');
    await user.selectOptions(screen.getByRole('combobox', { name: 'Employee' }), '1');
    await fillRequired(user, '1');
    await user.click(screen.getByRole('button', { name: /^(Save|Add software)/ }));

    await waitFor(() => expect(screen.getByTestId('where')).toHaveTextContent('/software/7'));
    expect(posts(calls)).toHaveLength(3);
    expect(screen.getByRole('dialog')).toHaveTextContent('Claude Team added, but it was not assigned: Not enough seats');
  });

  it('explains when the user cannot see employees, and still saves the software', async () => {
    access.employees = false;
    const user = userEvent.setup();
    const calls = setupApi();
    renderNew();
    expect(await screen.findByText(/Assigning software needs access to Employees/)).toBeInTheDocument();
    expect(screen.queryByRole('group', { name: 'Assign to' })).not.toBeInTheDocument();
    await fillRequired(user, '5');
    await user.click(screen.getByRole('button', { name: /^(Save|Add software)/ }));

    await waitFor(() => expect(screen.getByTestId('where')).toHaveTextContent('/software/7'));
    expect(posts(calls).map((c) => c.path)).toEqual(['/api/software/products', '/api/software/products/7/subscriptions']);
  });
});

describe('SoftwareForm fields', () => {
  beforeEach(() => {
    mockedApi.mockReset();
    access.employees = true;
  });

  it('offers Desktop/Mobile as one software type and has no Owner field', async () => {
    setupApi();
    renderNew();
    const type = await screen.findByRole('combobox', { name: 'Software type' });
    const options = within(type).getAllByRole('option').map((o) => o.textContent);
    expect(options).toContain('Desktop/Mobile');
    expect(options).not.toContain('Desktop');
    expect(options).not.toContain('Mobile');
    expect(screen.queryByText('Owner', { exact: true })).not.toBeInTheDocument();
  });

  it('asks for the software version beside the product name', async () => {
    setupApi();
    renderNew();
    const name = await screen.findByRole('textbox', { name: 'Name' });
    const version = screen.getByRole('textbox', { name: 'Software version' });
    expect(name.compareDocumentPosition(version) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it('does not ask for a license model', async () => {
    setupApi();
    renderNew();
    await screen.findByRole('combobox', { name: 'Billing cycle' });
    expect(screen.queryByRole('combobox', { name: 'License model' })).not.toBeInTheDocument();
    expect(screen.queryByText('License model')).not.toBeInTheDocument();
    expect(screen.queryByRole('option', { name: 'Per device' })).not.toBeInTheDocument();
  });

  it('asks for at least one seat instead of treating empty as unlimited', async () => {
    setupApi();
    renderNew();
    const seats = await screen.findByRole('spinbutton', { name: /Seat count/ });
    expect(seats).toHaveAttribute('placeholder', 'e.g. 10');
    expect(screen.queryByPlaceholderText('Empty = unlimited')).not.toBeInTheDocument();
    expect(screen.getByText('How many users or devices this plan covers (at least 1).')).toBeInTheDocument();
  });

  it('names the cost after the billing cycle, as the full amount for the plan', async () => {
    const user = userEvent.setup();
    setupApi();
    renderNew();
    expect(await screen.findByRole('spinbutton', { name: /^Total cost per year/ })).toBeInTheDocument();
    expect(screen.queryByText('Cost per period')).not.toBeInTheDocument();
    expect(screen.getByText('The full amount for the whole plan (all seats), not the price of one seat.')).toBeInTheDocument();

    const cycle = screen.getByRole('combobox', { name: 'Billing cycle' });
    await user.selectOptions(cycle, 'MONTHLY');
    expect(screen.getByRole('spinbutton', { name: /^Total cost per month/ })).toBeInTheDocument();
    await user.selectOptions(cycle, 'QUARTERLY');
    expect(screen.getByRole('spinbutton', { name: /^Total cost per quarter/ })).toBeInTheDocument();
    await user.selectOptions(cycle, 'CUSTOM');
    await user.type(screen.getByRole('spinbutton', { name: 'Custom cycle (months)' }), '18');
    expect(screen.getByRole('spinbutton', { name: /^Total cost per 18 months/ })).toBeInTheDocument();
    await user.selectOptions(cycle, 'ONE_TIME');
    expect(screen.getByRole('spinbutton', { name: /^One-time cost/ })).toBeInTheDocument();
  });

  it('calls the onboarded date "In use since" and explains it', async () => {
    setupApi();
    renderNew();
    expect(await screen.findByText('In use since')).toBeInTheDocument();
    expect(screen.queryByText('Onboarded on')).not.toBeInTheDocument();
    expect(screen.getByText(/The day your team started using it/)).toBeInTheDocument();
  });
});

describe('SoftwareForm editing', () => {
  beforeEach(() => {
    mockedApi.mockReset();
    access.employees = true;
  });

  it('keeps the plain Department field, does not ask who uses it, and leaves a saved owner alone', async () => {
    const user = userEvent.setup();
    const sent: { method: string; body: Record<string, unknown> }[] = [];
    mockedApi.mockImplementation((path: string, init?: RequestInit) => {
      if (path === '/api/employees') return Promise.resolve(EMPLOYEES);
      if (path === '/api/software/products/7' && init?.method === 'PUT') {
        sent.push({ method: 'PUT', body: JSON.parse(String(init.body)) });
        return Promise.resolve({ id: 7 });
      }
      if (path === '/api/software/products/7') {
        return Promise.resolve({
          id: 7,
          name: 'Claude Team',
          version: '3.5',
          category: 'AI',
          software_type: null,
          description: null,
          website: null,
          product_url: null,
          owner_employee_id: 1,
          owner_name: 'Asha Rao',
          department: 'AIML',
          status: 'ACTIVE',
          notes: null,
          subscriptions: [],
        });
      }
      return Promise.reject(new Error(`unexpected ${path}`));
    });
    render(
      <NoticeProvider>
        <MemoryRouter initialEntries={['/software/7/edit']}>
          <Routes>
            <Route path="/software/:id/edit" element={<SoftwareForm />} />
            <Route path="/software/:id" element={<Where />} />
          </Routes>
        </MemoryRouter>
      </NoticeProvider>,
    );
    expect(await screen.findByRole('combobox', { name: 'Department' })).toHaveValue('AIML');
    expect(screen.queryByRole('group', { name: 'Assign to' })).not.toBeInTheDocument();
    expect(screen.queryByText('Owner', { exact: true })).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Save changes' }));
    await waitFor(() => expect(screen.getByTestId('where')).toHaveTextContent('/software/7'));
    expect(sent).toHaveLength(1);
    expect(sent[0].body).toMatchObject({ name: 'Claude Team', version: '3.5', department: 'AIML' });
    expect(sent[0].body).not.toHaveProperty('owner_employee_id');
  });

  it('keeps the saved license model of an older usage-based plan', async () => {
    const user = userEvent.setup();
    const subPuts: Record<string, unknown>[] = [];
    mockedApi.mockImplementation((path: string, init?: RequestInit) => {
      if (path === '/api/employees') return Promise.resolve(EMPLOYEES);
      if (path === '/api/software/products/5' && init?.method === 'PUT') return Promise.resolve({ id: 5 });
      if (path === '/api/software/subscriptions/11' && init?.method === 'PUT') {
        subPuts.push(JSON.parse(String(init.body)));
        return Promise.resolve({ id: 11 });
      }
      if (path === '/api/software/products/5') {
        return Promise.resolve(
          product([
            subscription({ license_model: 'USAGE', billing_cycle: 'MONTHLY', seat_count: null, unit_price: null }),
          ]),
        );
      }
      return Promise.reject(new Error(`unexpected ${path}`));
    });
    render(
      <NoticeProvider>
        <MemoryRouter initialEntries={['/software/5/edit']}>
          <Routes>
            <Route path="/software/:id/edit" element={<SoftwareForm />} />
            <Route path="/software/:id" element={<Where />} />
          </Routes>
        </MemoryRouter>
      </NoticeProvider>,
    );
    const planName = await screen.findByPlaceholderText('e.g. Business Premium');
    // A usage-based plan has no seats, so the seat rule does not block it.
    expect(screen.queryByRole('spinbutton', { name: /Seat count/ })).not.toBeInTheDocument();
    expect(screen.queryByText('License model')).not.toBeInTheDocument();
    await user.clear(planName);
    await user.type(planName, 'Pay as you go');
    await user.click(screen.getByRole('button', { name: 'Save changes' }));

    await waitFor(() => expect(screen.getByTestId('where')).toHaveTextContent('/software/5'));
    expect(subPuts).toEqual([{ plan_name: 'Pay as you go' }]);
  });

  it('never shows the plan fields with their defaults before the saved plan is filled in', async () => {
    mockedApi.mockImplementation((path: string) => {
      if (path === '/api/employees') return Promise.resolve(EMPLOYEES);
      if (path === '/api/software/products/5') {
        return Promise.resolve(
          product([
            subscription({
              plan_name: 'Pay as you go',
              license_model: 'USAGE',
              billing_cycle: 'MONTHLY',
              seat_count: null,
              unit_price: null,
            }),
          ]),
        );
      }
      return Promise.reject(new Error(`unexpected ${path}`));
    });
    // What the page showed every time its DOM changed, from the first moment the plan fields existed.
    const planNames: string[] = [];
    const seatFields: boolean[] = [];
    const watcher = new MutationObserver(() => {
      const planName = document.querySelector<HTMLInputElement>('input[placeholder="e.g. Business Premium"]');
      if (!planName) return;
      planNames.push(planName.value);
      seatFields.push(document.querySelector('input[aria-describedby="seat-count-hint"]') !== null);
    });
    watcher.observe(document.body, { childList: true, subtree: true, attributes: true, characterData: true });
    try {
      render(
        <NoticeProvider>
          <MemoryRouter initialEntries={['/software/5/edit']}>
            <Routes>
              <Route path="/software/:id/edit" element={<SoftwareForm />} />
              <Route path="/software/:id" element={<Where />} />
            </Routes>
          </MemoryRouter>
        </NoticeProvider>,
      );
      const planName = await screen.findByPlaceholderText('e.g. Business Premium');
      await waitFor(() => expect(planName).toHaveValue('Pay as you go'));
    } finally {
      watcher.disconnect();
    }

    // The plan fields appeared at least once, and never as the empty defaults of a new plan.
    expect(planNames.length).toBeGreaterThan(0);
    expect(planNames.every((name) => name === 'Pay as you go')).toBe(true);
    // A usage-based plan has no seats, so no seat-count field was ever on screen.
    expect(seatFields.every((shown) => !shown)).toBe(true);
  });
});
