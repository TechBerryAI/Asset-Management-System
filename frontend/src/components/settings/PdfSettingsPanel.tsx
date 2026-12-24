import { useEffect, useState, type FormEvent } from 'react';
import { api, downloadFile, fetchAuthorizedBlob } from '../../api/client';
import { useAuth } from '../../auth/AuthContext';
import { formatIstDateTime } from '../../format';
import { useNotice } from '../../notice/NoticeContext';

type PdfInfo = {
  available: boolean;
  file_name: string | null;
  size_bytes: number | null;
  uploaded_by: string | null;
  uploaded_at: string | null;
  can_upload: boolean;
};

export type PdfSettingsConfig = {
  apiPath: string;
  title: string;
  intro: string;
  emptyAdmin: string;
  emptyUser: string;
  uploadTitle: string;
  uploadHint: string;
  uploadedNotice: string;
  downloadFallback: string;
  frameTitle: string;
  inputName: string;
};

function fileSize(bytes: number | null) {
  if (!bytes) return '';
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

/** Settings PDF: read it on this page, or download it. Admins can upload a new file. */
export default function PdfSettingsPanel({ config }: { config: PdfSettingsConfig }) {
  const { isAdmin } = useAuth();
  const { notify } = useNotice();
  const [info, setInfo] = useState<PdfInfo | null>(null);
  const [pdfUrl, setPdfUrl] = useState<string | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  async function load() {
    setError('');
    const next = await api<PdfInfo>(config.apiPath);
    setInfo(next);
    if (!next.available) {
      setPdfUrl((current) => {
        if (current) URL.revokeObjectURL(current);
        return null;
      });
      return;
    }
    const blob = await fetchAuthorizedBlob(`${config.apiPath}/file`);
    const url = URL.createObjectURL(blob);
    setPdfUrl((current) => {
      if (current) URL.revokeObjectURL(current);
      return url;
    });
  }

  useEffect(() => {
    load().catch((err) => setError(err instanceof Error ? err.message : `Could not load the ${config.title.toLowerCase()}`));
    return () => {
      setPdfUrl((current) => {
        if (current) URL.revokeObjectURL(current);
        return null;
      });
    };
    // Load once when the tab opens.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [config.apiPath]);

  async function onUpload(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const formEl = e.currentTarget;
    const input = formEl.elements.namedItem(config.inputName) as HTMLInputElement | null;
    const file = input?.files?.[0];
    if (!file) {
      setError('Choose a PDF file first.');
      return;
    }
    if (file.type && file.type !== 'application/pdf' && !file.name.toLowerCase().endsWith('.pdf')) {
      setError(`The ${config.title.toLowerCase()} must be a PDF file.`);
      return;
    }
    const body = new FormData();
    body.append('file', file);
    setBusy(true);
    setError('');
    try {
      await api<PdfInfo>(config.apiPath, { method: 'POST', body });
      formEl.reset();
      await load();
      notify(config.uploadedNotice);
    } catch (err) {
      setError(err instanceof Error ? err.message : `Could not upload the ${config.title.toLowerCase()}`);
    } finally {
      setBusy(false);
    }
  }

  async function onDownload() {
    if (!info?.available) return;
    setError('');
    try {
      await downloadFile(`${config.apiPath}/file?download=true`, info.file_name || config.downloadFallback);
    } catch (err) {
      setError(err instanceof Error ? err.message : `Could not download the ${config.title.toLowerCase()}`);
    }
  }

  function onOpen() {
    if (pdfUrl) window.open(pdfUrl, '_blank', 'noopener,noreferrer');
  }

  return (
    <div className="user-manual">
      <section className="panel">
        <div className="panel-toolbar">
          <div>
            <h2>{config.title}</h2>
            <p className="muted">{config.intro}</p>
          </div>
          {info?.available ? (
            <div className="user-manual-actions">
              <button type="button" className="btn" onClick={onOpen} disabled={!pdfUrl}>
                Open in new tab
              </button>
              <button type="button" className="btn primary" onClick={onDownload}>
                Download PDF
              </button>
            </div>
          ) : null}
        </div>

        {error ? <div className="alert error">{error}</div> : null}

        {info?.available ? (
          <p className="muted user-manual-meta">
            {info.file_name}
            {info.size_bytes ? ` · ${fileSize(info.size_bytes)}` : ''}
            {info.uploaded_by ? ` · uploaded by ${info.uploaded_by}` : ''}
            {info.uploaded_at ? ` · ${formatIstDateTime(info.uploaded_at)}` : ''}
          </p>
        ) : info ? (
          <p className="muted">{isAdmin ? config.emptyAdmin : config.emptyUser}</p>
        ) : (
          <p className="muted">Loading the {config.title.toLowerCase()}…</p>
        )}

        {pdfUrl ? (
          <iframe className="user-manual-frame" title={config.frameTitle} src={pdfUrl} />
        ) : info?.available ? (
          <p className="muted">The PDF could not be shown. Use Download PDF instead.</p>
        ) : null}
      </section>

      {isAdmin ? (
        <form className="panel form-grid" onSubmit={onUpload}>
          <h2 className="full">{config.uploadTitle}</h2>
          <p className="muted full">{config.uploadHint}</p>
          <label className="full">
            PDF file
            <input name={config.inputName} type="file" accept="application/pdf,.pdf" />
          </label>
          <div className="form-actions">
            <button className="btn primary" type="submit" disabled={busy}>
              {busy ? 'Uploading…' : info?.available ? 'Replace PDF' : 'Upload PDF'}
            </button>
          </div>
        </form>
      ) : null}
    </div>
  );
}
