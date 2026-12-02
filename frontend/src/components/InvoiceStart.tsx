import { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { api, downloadFile } from '../api/client';
import { approvalAmount } from '../approvalFormat';
import { useAuth } from '../auth/AuthContext';
import { formatAssetTypeName, formatDisplayDate } from '../format';
import { useNotice } from '../notice/NoticeContext';
import type { AssetType, InvoiceImportRow } from '../types';
import SearchableSelect from './SearchableSelect';
import StatusBadge from './StatusBadge';

const MAX_BYTES = 10 * 1024 * 1024;
const WAITING = new Set(['READY_FOR_REVIEW', 'NEEDS_MANUAL']);

/**
 * The one place an invoice PDF is uploaded. The PDF is read into a draft with one row
 * per unit, then opens for review; no asset exists until a person registers them there.
 * assetTypeId (optional) fills only the units the invoice does not name a type for.
 */
export function InvoiceUploadButton({ assetTypeId, label = 'Upload invoice PDF' }: { assetTypeId?: string; label?: string }) {
  const { notify } = useNotice();
  const navigate = useNavigate();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  async function upload(file: File | undefined) {
    if (!file) return;
    if (file.size > MAX_BYTES) return setError('The PDF is larger than 10 MB.');
    if (!file.name.toLowerCase().endsWith('.pdf')) return setError('Upload the invoice as a PDF.');
    setBusy(true);
    setError('');
    try {
      const fd = new FormData();
      fd.set('file', file, file.name);
      if (assetTypeId) fd.set('asset_type_id', assetTypeId);
      const row = await api<InvoiceImportRow>('/api/invoice-imports', { method: 'POST', body: fd });
      notify(
        row.status === 'DUPLICATE'
          ? `${row.reference_no}: this file was uploaded before.`
          : `${row.reference_no} read: ${row.items.length} unit(s) found. Check them before registering.`,
      );
      navigate(`/assets/invoices/${row.id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Upload failed');
    } finally {
      setBusy(false);
    }
  }

  return (
    <span className="invoice-upload">
      <label className={`btn primary file-btn${busy ? ' is-busy' : ''}`}>
        {busy ? 'Reading…' : label}
        <input
          type="file"
          accept="application/pdf,.pdf"
          aria-label={label}
          disabled={busy}
          onChange={(e) => {
            void upload(e.target.files?.[0]);
            e.target.value = '';
          }}
        />
      </label>
      {error ? (
        <span className="alert error" role="alert">
          {error}
        </span>
      ) : null}
    </span>
  );
}

export function RequirementFormButton() {
  return (
    <button
      type="button"
      className="btn"
      onClick={() => void downloadFile('/api/invoice-imports/requirement-form', 'asset-information-requirement-form.pdf')}
    >
      Vendor requirement form
    </button>
  );
}

/** Add asset → From an invoice PDF: upload, then the drafts still waiting for a person. */
export default function InvoiceStart({ types, defaultTypeId = '' }: { types: AssetType[]; defaultTypeId?: string }) {
  const { canWrite } = useAuth();
  const [typeId, setTypeId] = useState(defaultTypeId);
  const [rows, setRows] = useState<InvoiceImportRow[] | null>(null);
  const [error, setError] = useState('');

  useEffect(() => {
    api<InvoiceImportRow[]>('/api/invoice-imports')
      .then((all) => setRows(all.filter((r) => WAITING.has(r.status))))
      .catch((err) => setError(err instanceof Error ? err.message : 'Could not load invoices'));
  }, []);

  return (
    <div className="invoice-start">
      <section className="panel">
        <h2>Register assets from a vendor invoice</h2>
        <ol className="invoice-steps">
          <li>Upload the invoice PDF. It is read into a draft with one row per unit.</li>
          <li>Check each unit beside the original invoice and correct anything that was misread.</li>
          <li>Register the assets. Nothing is created before this step.</li>
        </ol>
        {canWrite('invoices') ? (
          <div className="invoice-start-form">
            <label>
              Asset type <span className="muted">(optional)</span>
              <SearchableSelect
                value={typeId}
                placeholder="Detect from the invoice"
                options={types.map((t) => ({ value: String(t.id), label: formatAssetTypeName(t.name) }))}
                onChange={setTypeId}
              />
              <small className="muted">Used for units the invoice does not name a type for. You can change each unit next.</small>
            </label>
            <div className="invoice-start-actions">
              <InvoiceUploadButton assetTypeId={typeId || undefined} />
              <RequirementFormButton />
            </div>
          </div>
        ) : (
          <p className="muted">You can view invoice drafts but not upload them.</p>
        )}
      </section>

      <section className="panel">
        <div className="panel-toolbar">
          <h2>Invoices waiting for review</h2>
          <Link to="/assets/invoices">All invoice imports</Link>
        </div>
        {error ? <div className="alert error">{error}</div> : null}
        {rows === null && !error ? <p className="muted">Loading…</p> : null}
        {rows && rows.length === 0 ? <p className="muted">No invoice is waiting for review.</p> : null}
        {rows && rows.length > 0 ? (
          <div className="table-scroll">
            <table className="audit-table">
              <thead>
                <tr>
                  <th>Reference</th>
                  <th>Vendor</th>
                  <th>Invoice</th>
                  <th>Date</th>
                  <th>Units</th>
                  <th>Total</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.id}>
                    <td className="nowrap">
                      <Link to={`/assets/invoices/${r.id}`}>{r.reference_no}</Link>
                    </td>
                    <td>{r.vendor_name || '—'}</td>
                    <td>{r.invoice_no || '—'}</td>
                    <td>{formatDisplayDate(r.invoice_date)}</td>
                    <td>{r.items.length}</td>
                    <td className="nowrap">{approvalAmount(r.grand_total, r.currency)}</td>
                    <td>
                      <StatusBadge status={r.status} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : null}
      </section>
    </div>
  );
}
