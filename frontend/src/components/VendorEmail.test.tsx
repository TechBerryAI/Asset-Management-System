import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { api } from '../api/client';
import type { EmailDraft, Vendor } from '../types';
import { EmailVendorDialog } from './VendorEmail';

// Condition photos are IT Admin evidence; the tests choose who is signed in.
const auth = vi.hoisted(() => ({ canHandlePhotoEvidence: true }));
vi.mock('../auth/AuthContext', () => ({ useAuth: () => ({ canHandlePhotoEvidence: auth.canHandlePhotoEvidence }) }));
vi.mock('../notice/NoticeContext', () => ({ useNotice: () => ({ notify: vi.fn() }) }));
vi.mock('../api/client', () => ({ api: vi.fn() }));
const mockedApi = vi.mocked(api);

const vendor: Vendor = {
  id: 4,
  vendor_code: 'VEN-004',
  name: 'QuickFix Services',
  contact_person: 'Ravi',
  email: 'info@quickfix.example.com',
  phone: null,
  address: null,
  gst_number: null,
  status: 'Active',
};

function draft(attachments: EmailDraft['attachments']): EmailDraft {
  return {
    template_code: 'REPAIR_REQUEST',
    reference_no: 'AM-REP-00007',
    vendor_id: 4,
    vendor_name: 'QuickFix Services',
    to: ['repairs@quickfix.example.com'],
    cc: [],
    allowed_to: ['repairs@quickfix.example.com'],
    subject: '[AM-REP-00007] Repair request',
    body: 'Please repair the laptop.',
    attachments,
    smtp_ready: true,
  };
}

/** The attachment ids the dialog sent with the email. */
function sentAttachments(): unknown {
  const call = mockedApi.mock.calls.find(([path]) => path === '/api/repairs/7/email');
  const init = call?.[1] as RequestInit | undefined;
  return JSON.parse(String(init?.body)).attachment_file_ids;
}

function open() {
  return render(<EmailVendorDialog repairId={7} vendors={[vendor]} onClose={() => undefined} onSent={() => undefined} />);
}

beforeEach(() => {
  auth.canHandlePhotoEvidence = true;
  mockedApi.mockReset();
});

describe('EmailVendorDialog photo attachments', () => {
  it('lets an IT Admin attach the condition photos', async () => {
    const user = userEvent.setup();
    mockedApi.mockImplementation((path: string) =>
      path.includes('/email-draft')
        ? Promise.resolve(draft([{ id: 11, label: 'Front', file_name: 'front.jpg' }]))
        : Promise.resolve({ status: 'SENT', to_addrs: 'repairs@quickfix.example.com' }),
    );
    open();

    expect(await screen.findByRole('checkbox', { name: 'Front' })).toBeChecked();
    await user.click(screen.getByRole('button', { name: /send/i }));
    expect(sentAttachments()).toEqual([11]);
  });

  it('tells anyone else the photos are handled by an IT Admin, and sends none', async () => {
    auth.canHandlePhotoEvidence = false;
    const user = userEvent.setup();
    mockedApi.mockImplementation((path: string) =>
      path.includes('/email-draft')
        ? Promise.resolve(draft([]))
        : Promise.resolve({ status: 'SENT', to_addrs: 'repairs@quickfix.example.com' }),
    );
    open();

    expect(await screen.findByText(/Condition photos are attached by an Admin or IT Admin/)).toBeInTheDocument();
    expect(screen.queryByText(/No condition-check photos for this repair/)).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /send/i }));
    expect(sentAttachments()).toEqual([]);
  });

  it('keeps the plain message for an IT Admin when the repair has no photos', async () => {
    mockedApi.mockResolvedValue(draft([]));
    open();
    expect(await screen.findByText(/No condition-check photos for this repair to attach/)).toBeInTheDocument();
  });
});
