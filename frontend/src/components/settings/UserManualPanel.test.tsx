import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { api, downloadFile, fetchAuthorizedBlob } from '../../api/client';
import { NoticeProvider } from '../../notice/NoticeContext';
import UserManualPanel from './UserManualPanel';

vi.mock('../../api/client', () => ({
  api: vi.fn(),
  downloadFile: vi.fn(),
  fetchAuthorizedBlob: vi.fn(),
}));

const auth = vi.hoisted(() => ({ isAdmin: false }));

vi.mock('../../auth/AuthContext', () => ({
  useAuth: () => ({ isAdmin: auth.isAdmin }),
}));

const mockedApi = vi.mocked(api);
const mockedBlob = vi.mocked(fetchAuthorizedBlob);
const mockedDownload = vi.mocked(downloadFile);

const uploaded = {
  available: true,
  file_name: 'How-to-use.pdf',
  size_bytes: 2048,
  uploaded_by: 'Admin User',
  uploaded_at: '2026-12-24T05:00:00Z',
  can_upload: false,
};

function renderPanel() {
  return render(
    <NoticeProvider>
      <UserManualPanel />
    </NoticeProvider>,
  );
}

describe('UserManualPanel', () => {
  beforeEach(() => {
    auth.isAdmin = false;
    mockedApi.mockReset();
    mockedBlob.mockReset();
    mockedDownload.mockReset();
    URL.createObjectURL = vi.fn(() => 'blob:manual');
    URL.revokeObjectURL = vi.fn();
  });

  it('shows the PDF and lets a user download it', async () => {
    mockedApi.mockResolvedValue(uploaded);
    mockedBlob.mockResolvedValue(new Blob(['%PDF-1.4'], { type: 'application/pdf' }));
    mockedDownload.mockResolvedValue(undefined);
    const user = userEvent.setup();
    renderPanel();

    expect(await screen.findByTitle('User manual PDF')).toHaveAttribute('src', 'blob:manual');
    expect(screen.getByText(/How-to-use.pdf/)).toBeInTheDocument();
    expect(screen.queryByLabelText('PDF file')).toBeNull();

    await user.click(screen.getByRole('button', { name: 'Download PDF' }));
    expect(mockedDownload).toHaveBeenCalledWith('/api/user-manual/file?download=true', 'How-to-use.pdf');
  });

  it('lets an Admin upload a PDF', async () => {
    auth.isAdmin = true;
    mockedApi
      .mockResolvedValueOnce({ ...uploaded, available: false, file_name: null, can_upload: true })
      .mockResolvedValueOnce({ ...uploaded, can_upload: true })
      .mockResolvedValueOnce({ ...uploaded, can_upload: true });
    mockedBlob.mockResolvedValue(new Blob(['%PDF-1.4'], { type: 'application/pdf' }));
    const user = userEvent.setup();
    renderPanel();

    expect(await screen.findByText(/No user manual is uploaded yet/)).toBeInTheDocument();
    const file = new File(['%PDF-1.4'], 'manual.pdf', { type: 'application/pdf' });
    const input = screen.getByLabelText('PDF file') as HTMLInputElement;
    await user.upload(input, file);
    expect(input.files).toHaveLength(1);
    await user.click(screen.getByRole('button', { name: 'Upload PDF' }));

    await waitFor(() => expect(mockedApi).toHaveBeenCalledWith('/api/user-manual', expect.objectContaining({ method: 'POST' })));
    expect(await screen.findByTitle('User manual PDF')).toBeInTheDocument();
  });
});
