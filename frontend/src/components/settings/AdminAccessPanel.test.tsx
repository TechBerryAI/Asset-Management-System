import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { api, downloadFile, fetchAuthorizedBlob } from '../../api/client';
import { NoticeProvider } from '../../notice/NoticeContext';
import AdminAccessPanel from './AdminAccessPanel';

vi.mock('../../api/client', () => ({
  api: vi.fn(),
  downloadFile: vi.fn(),
  fetchAuthorizedBlob: vi.fn(),
}));

const mockedApi = vi.mocked(api);
const mockedBlob = vi.mocked(fetchAuthorizedBlob);
const mockedDownload = vi.mocked(downloadFile);

const record = {
  status: 'Approved',
  access_type: 'Admin & USB access',
  duration: '6 months',
  subject: 'Need Approval for Admin & USB Access',
  requested_by: 'Chetan Gore',
  requested_by_email: 'chetan.gore@techberryinfotech.com',
  requested_at: '2026-12-21',
  approved_by: 'Unmesh Tari',
  approved_by_title: 'Director',
  approved_by_email: 'unmesh.tari@techberryinfotech.com',
  approved_at: '2026-12-21',
  next_review: '2027-06-20',
  users: [{ name: 'Rahul Roshan' }, { name: 'Chetan Gore' }, { name: 'Ankur Rahate' }],
  proof: {
    available: true,
    file_name: 'admin-usb-access.png',
    size_bytes: 48225,
    content_type: 'image/png',
    uploaded_by: 'System',
    uploaded_at: '2026-12-24T05:00:00Z',
  },
  can_upload: true,
};

describe('AdminAccessPanel', () => {
  beforeEach(() => {
    mockedApi.mockReset();
    mockedBlob.mockReset();
    mockedDownload.mockReset();
    URL.createObjectURL = vi.fn(() => 'blob:approval');
    URL.revokeObjectURL = vi.fn();
  });

  it('shows who has Admin and USB access and lets an Admin download the proof', async () => {
    mockedApi.mockResolvedValue(record);
    mockedBlob.mockResolvedValue(new Blob(['png'], { type: 'image/png' }));
    mockedDownload.mockResolvedValue(undefined);
    const user = userEvent.setup();
    render(
      <NoticeProvider>
        <AdminAccessPanel />
      </NoticeProvider>,
    );

    expect(await screen.findByRole('heading', { name: 'Admin & USB access' })).toBeInTheDocument();
    expect(screen.getByText('Rahul Roshan')).toBeInTheDocument();
    expect(screen.getAllByText('Chetan Gore').length).toBeGreaterThan(0);
    expect(screen.getByText('Ankur Rahate')).toBeInTheDocument();
    expect(screen.getByText('Unmesh Tari, Director')).toBeInTheDocument();
    expect(screen.getByText('20/06/2027')).toBeInTheDocument();
    expect(screen.getByAltText('Approval email for Admin and USB access')).toHaveAttribute('src', 'blob:approval');

    await user.click(screen.getByRole('button', { name: 'Download' }));
    expect(mockedDownload).toHaveBeenCalledWith('/api/admin-access/file?download=true', 'admin-usb-access.png');
  });
});
