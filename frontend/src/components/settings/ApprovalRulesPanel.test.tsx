import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { api } from '../../api/client';
import { NoticeProvider } from '../../notice/NoticeContext';
import type { ApprovalRuleRow, ApproverOption } from '../../types';
import ApprovalRulesPanel from './ApprovalRulesPanel';

vi.mock('../../api/client', () => ({ api: vi.fn() }));
const mockedApi = vi.mocked(api);

const PEOPLE: ApproverOption[] = [
  { id: 1, name: 'Rahul Roshan', email: 'r@x.com', role: 'User', department: 'Operations', can_approve: true },
  { id: 2, name: 'Nikhil Raut', email: 'n@x.com', role: 'User', department: 'Operations', can_approve: true },
  { id: 3, name: 'Chetan Gore', email: 'c@x.com', role: 'User', department: 'HR', can_approve: true },
  { id: 4, name: 'Manohar Naik', email: 'm@x.com', role: 'User', department: 'Accounts', can_approve: true },
  { id: 5, name: 'Reader Only', email: 'ro@x.com', role: 'User', department: 'HR', can_approve: false },
];
const SETTINGS = { require_disposal_approval: false, reminders_enabled: true, allow_self_approval: false, require_quotation: true };

function show(rules: ApprovalRuleRow[], saved: unknown[] = []) {
  mockedApi.mockImplementation(async (path: string, options?: RequestInit) => {
    if (path === '/api/approvals/rules') {
      if (options?.method === 'PUT') saved.push(JSON.parse(String(options.body)));
      return rules;
    }
    if (path === '/api/approvals/approvers') return PEOPLE;
    if (path === '/api/settings/approvals') return SETTINGS;
    if (path === '/api/approvals/config-history') {
      return [{ id: 9, action: 'APPROVAL_RULES_CHANGED', summary: 'Saved 1 approval chain(s)', actor_name: 'Admin', created_at: '2026-12-01T05:00:00Z' }];
    }
    return [];
  });
  return render(
    <NoticeProvider>
      <ApprovalRulesPanel />
    </NoticeProvider>,
  );
}

describe('Approval rules panel', () => {
  beforeEach(() => mockedApi.mockReset());

  it('warns about the chains that are needed but missing, and offers the purchase chain to fill in', async () => {
    const user = userEvent.setup();
    show([]);
    const warning = await screen.findByRole('alert');
    expect(warning).toHaveTextContent('No approval chain is set up for: Procurement (new asset).');
    expect(warning).not.toHaveTextContent('Disposal'); // disposal approval is off, so no chain is needed
    expect(warning).not.toHaveTextContent('Replacement'); // a replacement needs no approval
    expect(screen.queryByRole('button', { name: 'Add Replacement chain' })).not.toBeInTheDocument();
    // With no chain there is nothing to save: the button stays off instead of saving an empty list.
    expect(screen.getByRole('button', { name: 'Save approval rules' })).toBeDisabled();
    expect(screen.getByText('Add a chain first.')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Add Procurement (new asset) chain' }));
    expect(screen.getByLabelText('Stage 1 name')).toHaveValue('Operations approval');
    expect(screen.getByLabelText('Stage 2 name')).toHaveValue('Accounts approval');
    // Nobody is named yet, so it cannot be saved.
    expect(screen.getByRole('button', { name: 'Save approval rules' })).toBeDisabled();
    expect(screen.getByText('Every stage needs at least one approver.')).toBeInTheDocument();
  });

  it('names the approvers of each stage, blocks people without access, and sends only names and stages', async () => {
    const user = userEvent.setup();
    const saved: unknown[] = [];
    show([], saved);
    await user.click(await screen.findByRole('button', { name: 'Add Procurement (new asset) chain' }));
    const ops = screen.getByRole('group', { name: 'Approvers for Operations approval', hidden: true });
    for (const name of ['Rahul Roshan', 'Nikhil Raut', 'Chetan Gore']) {
      await user.click(within(ops).getByRole('checkbox', { name: new RegExp(name), hidden: true }));
    }
    const acc = screen.getByRole('group', { name: 'Approvers for Accounts approval', hidden: true });
    expect(within(acc).getByRole('checkbox', { name: /Reader Only/, hidden: true })).toBeDisabled();
    expect(within(acc).getByText(/needs write access to Approvals/)).toBeInTheDocument();
    await user.click(within(acc).getByRole('checkbox', { name: /Manohar Naik/, hidden: true }));
    await user.click(screen.getByRole('button', { name: 'Save approval rules' }));
    await waitFor(() => expect(saved).toHaveLength(1));
    const body = saved[0] as { request_type: string; steps: { label: string; approver_user_ids: number[] }[] }[];
    expect(body).toHaveLength(1);
    expect(body[0].request_type).toBe('PROCUREMENT');
    expect(body[0].steps.map((s) => [s.label, s.approver_user_ids])).toEqual([
      ['Operations approval', [1, 2, 3]],
      ['Accounts approval', [4]],
    ]);
    // No amount range, department or backup fields exist any more.
    expect(JSON.stringify(body)).not.toMatch(/amount|department|backup/);
  });

  it('shows the saved chain with its approvers and keeps the page short', async () => {
    show([
      { id: 1, request_type: 'PROCUREMENT', name: 'Purchase', active: true, steps: [{ label: 'Operations approval', approver_user_ids: [1, 3], time_limit_days: 2 }] },
    ]);
    expect(await screen.findByText('Approvers: Rahul Roshan, Chetan Gore')).toBeInTheDocument();
    expect(screen.queryByText(/From ₹/)).not.toBeInTheDocument();
    expect(screen.queryByLabelText(/department/i)).not.toBeInTheDocument();
    expect(screen.queryByLabelText('Chain name')).not.toBeInTheDocument();
    expect(screen.queryByText(/not recommended/)).not.toBeInTheDocument();
    expect(screen.getByText('Purchases need a recommended vendor quotation before approval')).toBeInTheDocument();
    // Recent changes stay folded away until asked for.
    const history = await screen.findByText('Recent changes (1)');
    expect(history.closest('details')).not.toHaveAttribute('open');
  });

  it('has no holiday calendar and never asks for one', async () => {
    show([]);
    await screen.findByRole('alert');
    expect(screen.queryByText(/holiday/i)).not.toBeInTheDocument();
    expect(mockedApi.mock.calls.some(([path]) => String(path).includes('holidays'))).toBe(false);
  });
});
