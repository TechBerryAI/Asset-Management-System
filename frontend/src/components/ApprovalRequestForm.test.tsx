import { render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import ApprovalRequestForm from './ApprovalRequestForm';

vi.mock('../api/client', () => ({ api: vi.fn() }));

const auth = vi.hoisted(() => ({ isAdmin: false, isItAdmin: false }));
vi.mock('../auth/AuthContext', () => ({
  useAuth: () => ({ isAdmin: auth.isAdmin, isItAdmin: auth.isItAdmin, canRead: () => false }),
}));

function typeSelect() {
  return screen.getByRole('combobox', { name: /Request type/ });
}

function optionLabels() {
  return within(typeSelect()).getAllByRole('option').map((o) => o.textContent);
}

describe('New approval request: who can raise a Procurement request', () => {
  it('offers Procurement, and starts on it, to an IT Admin user', () => {
    auth.isAdmin = false;
    auth.isItAdmin = true;
    render(<ApprovalRequestForm onClose={() => undefined} onSaved={() => undefined} />);
    expect(optionLabels()).toContain('Procurement (new asset)');
    expect(typeSelect()).toHaveValue('PROCUREMENT');
    expect(screen.queryByText(/raised by Admin or IT Admin/)).not.toBeInTheDocument();
  });

  it('offers Procurement to an Admin without the IT Admin department', () => {
    auth.isAdmin = true;
    auth.isItAdmin = false;
    render(<ApprovalRequestForm onClose={() => undefined} onSaved={() => undefined} />);
    expect(optionLabels()).toContain('Procurement (new asset)');
    expect(typeSelect()).toHaveValue('PROCUREMENT');
  });

  it('does not offer Procurement to anyone else, even when the link asks for it', () => {
    auth.isAdmin = false;
    auth.isItAdmin = false;
    render(<ApprovalRequestForm defaults={{ request_type: 'PROCUREMENT' }} onClose={() => undefined} onSaved={() => undefined} />);
    expect(optionLabels()).not.toContain('Procurement (new asset)');
    expect(optionLabels()).toEqual(['Disposal', 'Other asset request']);
    expect(typeSelect()).toHaveValue('DISPOSAL');
    expect(screen.getByText('Purchase (Procurement) requests are raised by Admin or IT Admin.')).toBeInTheDocument();
  });

  it('keeps the other kinds available to an IT Admin user too', () => {
    auth.isAdmin = false;
    auth.isItAdmin = true;
    render(<ApprovalRequestForm defaults={{ request_type: 'OTHER' }} onClose={() => undefined} onSaved={() => undefined} />);
    expect(typeSelect()).toHaveValue('OTHER');
    expect(optionLabels()).toEqual(['Procurement (new asset)', 'Disposal', 'Other asset request']);
  });
});
