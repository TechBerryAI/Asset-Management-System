import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { api, downloadFile, fetchAuthorizedBlob } from '../../api/client';
import { NoticeProvider } from '../../notice/NoticeContext';
import FloorMapPanel from './FloorMapPanel';

vi.mock('../../api/client', () => ({
  api: vi.fn(),
  downloadFile: vi.fn(),
  fetchAuthorizedBlob: vi.fn(),
}));

vi.mock('../../auth/AuthContext', () => ({
  useAuth: () => ({ isAdmin: false }),
}));

const mockedApi = vi.mocked(api);
const mockedBlob = vi.mocked(fetchAuthorizedBlob);
const mockedDownload = vi.mocked(downloadFile);

const floor = {
  available: true,
  file_name: 'Floor-Map.pdf',
  size_bytes: 391806,
  uploaded_by: 'System',
  uploaded_at: '2026-12-24T05:00:00Z',
  can_upload: false,
};

const serverRoom = {
  available: true,
  file_name: 'Server-Room.pdf',
  size_bytes: 2887299,
  uploaded_by: 'System',
  uploaded_at: '2026-12-24T05:00:00Z',
  can_upload: false,
};

describe('FloorMapPanel', () => {
  beforeEach(() => {
    mockedApi.mockReset();
    mockedBlob.mockReset();
    mockedDownload.mockReset();
    let created = 0;
    URL.createObjectURL = vi.fn(() => {
      created += 1;
      return created === 1 ? 'blob:floor' : 'blob:server';
    });
    URL.revokeObjectURL = vi.fn();
    mockedApi.mockImplementation(async (path: string) => (path.includes('server-room') ? serverRoom : floor));
    mockedBlob.mockImplementation(async (path: string) =>
      path.includes('server-room')
        ? new Blob(['%PDF-1.3 server room'], { type: 'application/pdf' })
        : new Blob(['%PDF-1.5'], { type: 'application/pdf' }),
    );
  });

  it('shows the floor map and server room PDFs and lets a user download them', async () => {
    mockedDownload.mockResolvedValue(undefined);
    const user = userEvent.setup();
    render(
      <NoticeProvider>
        <FloorMapPanel />
      </NoticeProvider>,
    );

    expect(await screen.findByTitle('Floor map PDF')).toBeInTheDocument();
    expect(await screen.findByTitle('Server room PDF')).toBeInTheDocument();
    expect(screen.getByText(/Floor-Map.pdf/)).toBeInTheDocument();
    expect(screen.getByText(/Server-Room.pdf/)).toBeInTheDocument();
    expect(screen.queryByLabelText('PDF file')).toBeNull();

    const downloads = screen.getAllByRole('button', { name: 'Download PDF' });
    await user.click(downloads[0]);
    expect(mockedDownload).toHaveBeenCalledWith('/api/floor-map/file?download=true', 'Floor-Map.pdf');
    await user.click(downloads[1]);
    expect(mockedDownload).toHaveBeenCalledWith('/api/floor-map/server-room/file?download=true', 'Server-Room.pdf');
  });
});
