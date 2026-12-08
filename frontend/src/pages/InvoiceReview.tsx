import { useEffect, useMemo, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { api, fetchAuthorizedBlob } from '../api/client';
import { approvalAmount } from '../approvalFormat';
import { useAuth } from '../auth/AuthContext';
import ConfirmDialog from '../components/ConfirmDialog';
import ModuleLink from '../components/ModuleLink';
import PageHeader from '../components/PageHeader';
import StatusBadge from '../components/StatusBadge';
import { formatIstDateTime } from '../format';
import { useNotice } from '../notice/NoticeContext';
import type { AssetType, InvoiceImportRow, InvoiceIssue, InvoiceItem, Vendor } from '../types';

type Header = {
  vendor_id: string;
  invoice_no: string;
  invoice_date: string;
  due_date: string;
  po_number: string;
  currency: string;
  subtotal: string;
  cgst: string;
  sgst: string;
  igst: string;
  tax_total: string;
  grand_total: string;
};

const ITEM_COLUMNS: { key: keyof InvoiceItem; label: string; width?: string }[] = [
  { key: 'brand', label: 'Brand' },
  { key: 'model', label: 'Model' },
  { key: 'serial_number', label: 'Serial number' },
  { key: 'unit_price', label: 'Unit price', width: '7rem' },
  { key: 'tax_amount', label: 'Tax', width: '6rem' },
  { key: 'warranty_months', label: 'Warranty (months)', width: '6rem' },
  { key: 'processor', label: 'Processor' },
  { key: 'ram', label: 'RAM', width: '5rem' },
  { key: 'storage', label: 'Storage', width: '7rem' },
];

function headerFrom(row: InvoiceImportRow): Header {
  return {
    vendor_id: row.vendor_id ? String(row.vendor_id) : '',
    invoice_no: row.invoice_no ?? '',
    invoice_date: row.invoice_date ?? '',
    due_date: row.due_date ?? '',
    po_number: row.po_number ?? '',
    currency: row.currency ?? '',
    subtotal: row.subtotal ?? '',
    cgst: row.cgst ?? '',
    sgst: row.sgst ?? '',
    igst: row.igst ?? '',
    tax_total: row.tax_total ?? '',
    grand_total: row.grand_total ?? '',
  };
}

function emptyItem(): InvoiceItem {
  return {
    description: null, asset_type_id: null, brand: null, model: null, serial_number: null, unit_price: null,
    tax_amount: null, warranty_months: null, processor: null, ram: null, storage: null,
  };
}

export default function InvoiceReview() {
  const { id } = useParams();
  const { canWrite } = useAuth();
  const { notify } = useNotice();
  const canEdit = canWrite('invoices');
  const [row, setRow] = useState<InvoiceImportRow | null>(null);
  const [header, setHeader] = useState<Header | null>(null);
  const [items, setItems] = useState<InvoiceItem[]>([]);
  const [vendors, setVendors] = useState<Vendor[]>([]);
  const [types, setTypes] = useState<AssetType[]>([]);
  const [pdfUrl, setPdfUrl] = useState<string | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [dirty, setDirty] = useState(false);
  const [confirmApprove, setConfirmApprove] = useState(false);
  const [rejecting, setRejecting] = useState(false);
  const [reason, setReason] = useState('');

  function take(next: InvoiceImportRow) {
    setRow(next);
    setHeader(headerFrom(next));
    setItems(next.items);
    setDirty(false);
  }

  useEffect(() => {
    let url: string | null = null;
    api<InvoiceImportRow>(`/api/invoice-imports/${id}`)
      .then(take)
      .catch((err) => setError(err instanceof Error ? err.message : 'Could not load the invoice'));
    fetchAuthorizedBlob(`/api/invoice-imports/${id}/file`)
      .then((blob) => {
        url = URL.createObjectURL(blob);
        setPdfUrl(url);
      })
      .catch(() => setPdfUrl(null));
    api<Vendor[]>('/api/vendors').then(setVendors).catch(() => setVendors([]));
    api<AssetType[]>('/api/assets/types').then(setTypes).catch(() => setTypes([]));
    return () => {
      if (url) URL.revokeObjectURL(url);
    };
  }, [id]);

  const editable = Boolean(row && canEdit && ['READY_FOR_REVIEW', 'NEEDS_MANUAL'].includes(row.status));
  const errors = useMemo(() => (row?.issues ?? []).filter((i) => i.level === 'error'), [row]);
  const warnings = useMemo(() => (row?.issues ?? []).filter((i) => i.level === 'warning'), [row]);
  const extracted = (row?.extracted?.header ?? {}) as Record<string, unknown>;

  function fieldStatus(field: string) {
    if (!row) return null;
    const about = (i: InvoiceIssue) => i.field === field || Boolean(i.fields?.includes(field));
    if (row.issues.some((i) => about(i) && i.level === 'error')) return <span className="badge badge-red">Needs fixing</span>;
    if (row.issues.some((i) => about(i) && i.level === 'warning') || row.confidence?.[field] === 'low')
      return <span className="badge badge-amber">Check</span>;
    if (row.confidence?.[field] === 'high') return <span className="badge badge-green">Read from invoice</span>;
    // Nothing was read and nothing was typed (an IGST box on a CGST+SGST invoice): say so, rather than "Entered".
    const typed = String((header as Record<string, string> | null)?.[field] ?? '').trim();
    if (field !== 'vendor_id' && row.confidence?.[field] === undefined && !typed && !extracted[field])
      return <span className="badge badge-slate">Not on invoice</span>;
    return <span className="badge badge-slate">Entered</span>;
  }

  function setItem(index: number, key: keyof InvoiceItem, value: string) {
    setItems((list) =>
      list.map((it, i) =>
        i !== index
          ? it
          : {
              ...it,
              [key]: value === '' ? null : key === 'asset_type_id' || key === 'warranty_months' ? Number(value) : value,
            },
      ),
    );
    setDirty(true);
  }

  async function save(): Promise<InvoiceImportRow | null> {
    if (!header) return null;
    setBusy(true);
    setError('');
    try {
      const next = await api<InvoiceImportRow>(`/api/invoice-imports/${id}`, {
        method: 'PUT',
        body: JSON.stringify({
          vendor_id: header.vendor_id ? Number(header.vendor_id) : null,
          invoice_no: header.invoice_no.trim() || null,
          invoice_date: header.invoice_date || null,
          due_date: header.due_date || null,
          po_number: header.po_number.trim() || null,
          currency: header.currency.trim().toUpperCase() || null,
          subtotal: header.subtotal || null,
          cgst: header.cgst || null,
          sgst: header.sgst || null,
          igst: header.igst || null,
          tax_total: header.tax_total || null,
          grand_total: header.grand_total || null,
          items: items.map((it) => ({ ...it, confidence: undefined, asset_id: undefined, line_no: undefined })),
        }),
      });
      take(next);
      notify('Corrections saved and checked again.');
      return next;
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not save');
      return null;
    } finally {
      setBusy(false);
    }
  }

  async function approve() {
    setBusy(true);
    setError('');
    try {
      const next = await api<InvoiceImportRow>(`/api/invoice-imports/${id}/approve`, { method: 'POST' });
      take(next);
      setConfirmApprove(false);
      notify(`${next.items.length} asset(s) registered from ${next.reference_no}.`);
    } catch (err) {
      setConfirmApprove(false);
      setError(err instanceof Error ? err.message : 'Could not approve');
      void api<InvoiceImportRow>(`/api/invoice-imports/${id}`).then(take).catch(() => undefined);
    } finally {
      setBusy(false);
    }
  }

  async function reject() {
    setBusy(true);
    try {
      take(await api<InvoiceImportRow>(`/api/invoice-imports/${id}/reject`, { method: 'POST', body: JSON.stringify({ reason }) }));
      setRejecting(false);
      notify('Invoice rejected. No assets were created.');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not reject');
    } finally {
      setBusy(false);
    }
  }

  if (error && !row) return <div className="alert error">{error}</div>;
  if (!row || !header) return <p className="muted">Loading…</p>;

  const headerRows: { field: keyof Header; label: string; type?: string; maxLength?: number }[] = [
    { field: 'vendor_id', label: 'Vendor' },
    { field: 'invoice_no', label: 'Invoice number' },
    { field: 'invoice_date', label: 'Invoice date', type: 'date' },
    { field: 'due_date', label: 'Due date', type: 'date' },
    { field: 'po_number', label: 'PO number' },
    { field: 'currency', label: 'Currency', maxLength: 3 },
    { field: 'subtotal', label: 'Taxable value', type: 'number' },
    { field: 'cgst', label: 'CGST', type: 'number' },
    { field: 'sgst', label: 'SGST', type: 'number' },
    { field: 'igst', label: 'IGST', type: 'number' },
    { field: 'tax_total', label: 'Total tax', type: 'number' },
    { field: 'grand_total', label: 'Invoice total', type: 'number' },
  ];
  const ocrMean = row.extracted?.ocr?.mean ?? null;
  const alsoRead = [
    extracted.customer_name ? ['Billed to', `${String(extracted.customer_name)}${extracted.customer_gstin ? ` · ${String(extracted.customer_gstin)}` : ''}`] : null,
    extracted.payment_terms ? ['Payment terms', String(extracted.payment_terms)] : null,
    extracted.discount ? ['Discount', String(extracted.discount)] : null,
    extracted.round_off ? ['Round off', String(extracted.round_off)] : null,
    ocrMean !== null ? ['Scan read confidence', `${Math.round(ocrMean * 100)}%`] : null,
  ].filter((pair): pair is string[] => pair !== null);

  return (
    <div>
      <PageHeader
        title={`Register from invoice ${row.invoice_no || row.reference_no || ''}`.trim()}
        subtitle={`Assets › Add asset › ${row.reference_no} · uploaded by ${row.uploaded_by} on ${formatIstDateTime(row.created_at)} · read by ${row.extraction_method}`}
        actions={
          <>
            <Link className="btn" to="/assets/invoices">
              All invoice imports
            </Link>
            {editable ? (
              <>
                <button type="button" className="btn" disabled={busy} onClick={() => setRejecting(true)}>
                  Reject
                </button>
                <button type="button" className="btn" disabled={busy || !dirty} onClick={() => void save()}>
                  Save corrections
                </button>
                <button
                  type="button"
                  className="btn primary"
                  disabled={busy || dirty || !row.can_approve}
                  title={dirty ? 'Save your corrections first' : !row.can_approve ? 'Fix the problems listed first' : undefined}
                  onClick={() => setConfirmApprove(true)}
                >
                  {`Register ${items.length} asset${items.length === 1 ? '' : 's'}`}
                </button>
              </>
            ) : null}
          </>
        }
      />
      {error ? <div className="alert error">{error}</div> : null}
      {row.error ? <div className="alert warning">{row.error}</div> : null}
      <div className="invoice-status">
        <StatusBadge status={row.status} />
        {row.approved_by ? <span className="muted">Approved by {row.approved_by} on {formatIstDateTime(row.approved_at)}</span> : null}
        {row.rejected_reason ? <span className="muted">Rejected: {row.rejected_reason}</span> : null}
        {editable ? (
          <span className="muted">
            {errors.length} problem(s) to fix · {warnings.length} to check
          </span>
        ) : null}
      </div>

      <div className="invoice-layout">
        <section className="panel invoice-pdf">
          <h2>Original invoice</h2>
          {pdfUrl ? <iframe title="Invoice PDF" src={pdfUrl} /> : <p className="muted">The PDF could not be shown.</p>}
        </section>

        <section className="panel">
          <h2>Invoice details</h2>
          <table className="audit-table invoice-fields">
            <thead>
              <tr>
                <th>Field</th>
                <th>Value</th>
                <th>Read from PDF</th>
                <th>Validation</th>
              </tr>
            </thead>
            <tbody>
              {headerRows.map(({ field, label, type, maxLength }) => (
                <tr key={field}>
                  <td>{label}</td>
                  <td>
                    {field === 'vendor_id' ? (
                      <select
                        aria-label="Vendor"
                        value={header.vendor_id}
                        disabled={!editable}
                        onChange={(e) => {
                          setHeader({ ...header, vendor_id: e.target.value });
                          setDirty(true);
                        }}
                      >
                        <option value="">Not matched — choose…</option>
                        {vendors.map((v) => (
                          <option key={v.id} value={v.id}>
                            {v.name}
                          </option>
                        ))}
                      </select>
                    ) : (
                      <input
                        aria-label={label}
                        type={type ?? 'text'}
                        step={type === 'number' ? '0.01' : undefined}
                        maxLength={maxLength}
                        value={header[field]}
                        disabled={!editable}
                        onChange={(e) => {
                          setHeader({ ...header, [field]: e.target.value });
                          setDirty(true);
                        }}
                      />
                    )}
                  </td>
                  <td className="muted">
                    {field === 'vendor_id'
                      ? String(extracted.vendor_name ?? '—') + (extracted.vendor_gstin ? ` · ${String(extracted.vendor_gstin)}` : '')
                      : String(extracted[field] ?? '—')}
                  </td>
                  <td>{fieldStatus(field)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {alsoRead.length ? (
            <p className="muted invoice-extras" data-testid="invoice-extras">
              Also read from the PDF (not saved as fields):{' '}
              {alsoRead.map(([name, value]) => `${name}: ${value}`).join(' · ')}
            </p>
          ) : null}
          {row.issues.length ? (
            <ul className="issue-list">
              {row.issues.map((issue, i) => (
                <li key={i} className={`issue-${issue.level}`}>
                  {issue.line ? `Unit ${issue.line}: ` : ''}
                  {issue.message}
                </li>
              ))}
            </ul>
          ) : (
            <p className="muted">No problems found.</p>
          )}
        </section>
      </div>

      <section className="panel">
        <div className="panel-toolbar">
          <h2>Units ({items.length}) — one asset per row</h2>
          {editable ? (
            <button
              type="button"
              className="btn compact"
              onClick={() => {
                setItems([...items, emptyItem()]);
                setDirty(true);
              }}
            >
              Add unit
            </button>
          ) : null}
        </div>
        <div className="table-scroll">
          <table className="audit-table invoice-items">
            <thead>
              <tr>
                <th>#</th>
                <th>Asset type</th>
                {ITEM_COLUMNS.map((c) => (
                  <th key={c.key}>{c.label}</th>
                ))}
                <th>Asset</th>
                {editable ? <th /> : null}
              </tr>
            </thead>
            <tbody>
              {items.map((item, index) => {
                const lineIssues = row.issues.filter((i) => i.line === index + 1 && i.level === 'error');
                return (
                  <tr key={item.id ?? `new-${index}`} className={lineIssues.length ? 'has-issue' : ''}>
                    <td>{index + 1}</td>
                    <td>
                      <select
                        aria-label={`Unit ${index + 1} asset type`}
                        value={item.asset_type_id ?? ''}
                        disabled={!editable}
                        onChange={(e) => setItem(index, 'asset_type_id', e.target.value)}
                      >
                        <option value="">Choose…</option>
                        {types.map((t) => (
                          <option key={t.id} value={t.id}>
                            {t.name}
                          </option>
                        ))}
                      </select>
                    </td>
                    {ITEM_COLUMNS.map((c) => (
                      <td key={c.key}>
                        <input
                          aria-label={`Unit ${index + 1} ${c.label}`}
                          style={c.width ? { width: c.width } : undefined}
                          type={['unit_price', 'tax_amount', 'warranty_months'].includes(c.key) ? 'number' : 'text'}
                          value={item[c.key] == null ? '' : String(item[c.key])}
                          disabled={!editable}
                          className={item.confidence?.[c.key] === 'low' ? 'is-guess' : ''}
                          onChange={(e) => setItem(index, c.key, e.target.value)}
                        />
                      </td>
                    ))}
                    <td>
                      {item.asset_id ? (
                        <ModuleLink module="assets" to={`/assets/${item.asset_id}`}>
                          Open
                        </ModuleLink>
                      ) : (
                        '—'
                      )}
                    </td>
                    {editable ? (
                      <td>
                        <button
                          type="button"
                          className="btn compact"
                          aria-label={`Remove unit ${index + 1}`}
                          onClick={() => {
                            setItems(items.filter((_, i) => i !== index));
                            setDirty(true);
                          }}
                        >
                          Remove
                        </button>
                      </td>
                    ) : null}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        <p className="muted">
          Invoice total {approvalAmount(row.grand_total, row.currency)}. Values shaded amber were guessed by the reader; check
          them against the PDF.
        </p>
      </section>

      {confirmApprove ? (
        <ConfirmDialog
          title="Register assets from this invoice"
          tone="primary"
          confirmLabel={`Register ${items.length} asset(s)`}
          busyLabel="Registering…"
          busy={busy}
          onConfirm={() => void approve()}
          onCancel={() => setConfirmApprove(false)}
        >
          <p>
            {items.length} asset(s) will be added to inventory from invoice <strong>{row.invoice_no}</strong>, each with its
            serial number, cost and warranty. This is recorded with your name and cannot be applied twice.
          </p>
        </ConfirmDialog>
      ) : null}
      {rejecting ? (
        <ConfirmDialog
          title="Reject this invoice"
          confirmLabel="Reject"
          busy={busy}
          confirmDisabled={reason.trim().length < 3}
          onConfirm={() => void reject()}
          onCancel={() => setRejecting(false)}
        >
          <label>
            Reason
            <textarea rows={3} value={reason} onChange={(e) => setReason(e.target.value)} autoFocus />
          </label>
        </ConfirmDialog>
      ) : null}
    </div>
  );
}
