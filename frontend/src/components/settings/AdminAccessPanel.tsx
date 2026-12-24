import { useEffect, useState, type FormEvent } from 'react';
import { api, downloadFile, fetchAuthorizedBlob } from '../../api/client';
import { formatDisplayDate, formatIstDateTime } from '../../format';
import { useNotice } from '../../notice/NoticeContext';
import StatusBadge from '../StatusBadge';

type ProofInfo = {
  available: boolean;
  file_name: string | null;
  size_bytes: number | null;
  content_type: string | null;
  uploaded_by: string | null;
  uploaded_at: string | null;
};

type AdminAccessInfo = {
  status: string;
  access_type: string;
  duration: string;
  subject: string;
  requested_by: string;
  requested_by_email: string;
  requested_at: string;
  approved_by: string;
  approved_by_title: string;
  approved_by_email: string;
  approved_at: string;
  next_review: string;
  users: { name: string }[];
  proof: ProofInfo;
  can_upload: boolean;
};

function fileSize(bytes: number | null) {
  if (!bytes) return '';
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function isPdf(info: ProofInfo | undefined) {
  return Boolean(info?.content_type?.includes('pdf') || info?.file_name?.toLowerCase().endsWith('.pdf'));
}

/** Settings → Admin access: who has Admin and USB access, and the approval proof. */
export default function AdminAccessPanel() {
  const { notify } = useNotice();
  const [info, setInfo] = useState<AdminAccessInfo | null>(null);
  const [proofUrl, setProofUrl] = useState<string | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  async function load() {
    setError('');
    const next = await api<AdminAccessInfo>('/api/admin-access');
    setInfo(next);
    if (!next.proof.available) {
      setProofUrl((current) => {
        if (current) URL.revokeObjectURL(current);
        return null;
      });
      return;
    }
    const blob = await fetchAuthorizedBlob('/api/admin-access/file');
    const url = URL.createObjectURL(blob);
    setProofUrl((current) => {
      if (current) URL.revokeObjectURL(current);
      return url;
    });
  }

  useEffect(() => {
    load().catch((err) => setError(err instanceof Error ? err.message : 'Could not load Admin access'));
    return () => {
      setProofUrl((current) => {
        if (current) URL.revokeObjectURL(current);
        return null;
      });
    };
  }, []);

  async function onUpload(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const formEl = e.currentTarget;
    const input = formEl.elements.namedItem('admin_access_proof') as HTMLInputElement | null;
    const file = input?.files?.[0];
    if (!file) {
      setError('Choose a PDF or image of the approval first.');
      return;
    }
    const body = new FormData();
    body.append('file', file);
    setBusy(true);
    setError('');
    try {
      await api<AdminAccessInfo>('/api/admin-access', { method: 'POST', body });
      formEl.reset();
      await load();
      notify('Approval proof uploaded. Admins can now view or download it.');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not upload the approval proof');
    } finally {
      setBusy(false);
    }
  }

  async function onDownload() {
    if (!info?.proof.available) return;
    setError('');
    try {
      await downloadFile('/api/admin-access/file?download=true', info.proof.file_name || 'admin-usb-access.png');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not download the approval proof');
    }
  }

  function onOpen() {
    if (proofUrl) window.open(proofUrl, '_blank', 'noopener,noreferrer');
  }

  return (
    <div className="user-manual">
      <section className="panel">
        <div className="panel-toolbar">
          <div>
            <h2>Admin & USB access</h2>
            <p className="muted">People approved for Admin and USB access on company devices.</p>
          </div>
          {info ? <StatusBadge status={info.status === 'Approved' ? 'APPROVED' : info.status} /> : null}
        </div>

        {error ? <div className="alert error">{error}</div> : null}

        {info ? (
          <>
            <dl className="detail-list inline admin-access-facts">
              <div>
                <dt>Access</dt>
                <dd>{info.access_type}</dd>
              </div>
              <div>
                <dt>Duration</dt>
                <dd>{info.duration}</dd>
              </div>
              <div>
                <dt>Approved on</dt>
                <dd>{formatDisplayDate(info.approved_at)}</dd>
              </div>
              <div>
                <dt>Next review</dt>
                <dd>{formatDisplayDate(info.next_review)}</dd>
              </div>
              <div>
                <dt>Requested by</dt>
                <dd>
                  {info.requested_by}
                  <div className="muted">{info.requested_by_email}</div>
                </dd>
              </div>
              <div>
                <dt>Approved by</dt>
                <dd>
                  {info.approved_by}
                  {info.approved_by_title ? `, ${info.approved_by_title}` : ''}
                  <div className="muted">{info.approved_by_email}</div>
                </dd>
              </div>
              <div>
                <dt>Requested on</dt>
                <dd>{formatDisplayDate(info.requested_at)}</dd>
              </div>
              <div>
                <dt>Subject</dt>
                <dd>{info.subject}</dd>
              </div>
            </dl>

            <div className="table-scroll">
              <table className="admin-access-table">
                <thead>
                  <tr>
                    <th>#</th>
                    <th>Name</th>
                    <th>Access</th>
                    <th>Status</th>
                  </tr>
                </thead>
                <tbody>
                  {info.users.map((person, index) => (
                    <tr key={person.name}>
                      <td>{index + 1}</td>
                      <td>{person.name}</td>
                      <td>{info.access_type}</td>
                      <td>
                        <StatusBadge status="APPROVED" />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        ) : (
          <p className="muted">Loading Admin access…</p>
        )}
      </section>

      <section className="panel">
        <div className="panel-toolbar">
          <div>
            <h2>Approval proof</h2>
            <p className="muted">The approval email for this Admin and USB access.</p>
          </div>
          {info?.proof.available ? (
            <div className="user-manual-actions">
              <button type="button" className="btn" onClick={onOpen} disabled={!proofUrl}>
                Open in new tab
              </button>
              <button type="button" className="btn primary" onClick={onDownload}>
                Download
              </button>
            </div>
          ) : null}
        </div>

        {info?.proof.available ? (
          <p className="muted user-manual-meta">
            {info.proof.file_name}
            {info.proof.size_bytes ? ` · ${fileSize(info.proof.size_bytes)}` : ''}
            {info.proof.uploaded_by ? ` · uploaded by ${info.proof.uploaded_by}` : ''}
            {info.proof.uploaded_at ? ` · ${formatIstDateTime(info.proof.uploaded_at)}` : ''}
          </p>
        ) : info ? (
          <p className="muted">No approval proof is uploaded yet. Upload the approval email so Admins can see it.</p>
        ) : null}

        {proofUrl && isPdf(info?.proof) ? (
          <iframe className="user-manual-frame" title="Admin access approval PDF" src={proofUrl} />
        ) : proofUrl ? (
          <img className="admin-access-proof" src={proofUrl} alt="Approval email for Admin and USB access" />
        ) : info?.proof.available ? (
          <p className="muted">The approval proof could not be shown. Use Download instead.</p>
        ) : null}
      </section>

      <form className="panel form-grid" onSubmit={onUpload}>
        <h2 className="full">Upload approval proof</h2>
        <p className="muted full">
          Choose a PDF or image of the approval email. The new file replaces the current proof. Admins can then view it
          here or download it.
        </p>
        <label className="full">
          Approval file
          <input name="admin_access_proof" type="file" accept="application/pdf,.pdf,image/png,image/jpeg,image/webp,.png,.jpg,.jpeg,.webp" />
        </label>
        <div className="form-actions">
          <button className="btn primary" type="submit" disabled={busy}>
            {busy ? 'Uploading…' : info?.proof.available ? 'Replace proof' : 'Upload proof'}
          </button>
        </div>
      </form>
    </div>
  );
}
