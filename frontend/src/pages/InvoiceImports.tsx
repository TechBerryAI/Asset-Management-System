import { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { api } from '../api/client';
import { approvalAmount } from '../approvalFormat';
import { useAuth } from '../auth/AuthContext';
import { InvoiceUploadButton } from '../components/InvoiceStart';
import PageHeader from '../components/PageHeader';
import StatusBadge from '../components/StatusBadge';
import { formatDisplayDate, formatDisplayDateTime } from '../format';
import type { InvoiceImportRow } from '../types';

/** Assets → Invoice imports: every invoice uploaded through Add asset, and what became of it. */
export default function InvoiceImports() {
  const { canWrite } = useAuth();
  const navigate = useNavigate();
  const [rows, setRows] = useState<InvoiceImportRow[] | null>(null);
  const [error, setError] = useState('');

  useEffect(() => {
    api<InvoiceImportRow[]>('/api/invoice-imports')
      .then((all) => {
        setRows(all);
        setError('');
      })
      .catch((err) => setError(err instanceof Error ? err.message : 'Could not load invoices'));
  }, []);

  return (
    <div>
      <PageHeader
        title="Invoice imports"
        subtitle="Vendor invoices uploaded from Add asset. Assets are registered only after a person checks each unit."
        actions={
          <>
            <Link className="btn" to="/assets">
              Back to assets
            </Link>
            {canWrite('assets') ? (
              <Link className="btn" to="/assets/new">
                Add asset from a bill
              </Link>
            ) : null}
            {/* The multi-unit import: one invoice, one row per unit, checked here before any asset exists. It was only
                offered to people who could not add assets by hand, which left people with both rights no way in. */}
            {canWrite('invoices') ? <InvoiceUploadButton /> : null}
          </>
        }
      />
      {error ? <div className="alert error">{error}</div> : null}
      <section className="panel">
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
                <th>Uploaded</th>
              </tr>
            </thead>
            <tbody>
              {rows === null ? (
                <tr>
                  <td colSpan={8} className="muted">
                    Loading…
                  </td>
                </tr>
              ) : rows.length === 0 ? (
                <tr>
                  <td colSpan={8} className="muted">
                    No invoices uploaded yet.
                  </td>
                </tr>
              ) : (
                rows.map((r) => (
                  <tr key={r.id} className="audit-row" onClick={() => navigate(`/assets/invoices/${r.id}`)}>
                    <td className="nowrap">
                      <Link to={`/assets/invoices/${r.id}`} onClick={(e) => e.stopPropagation()}>
                        {r.reference_no}
                      </Link>
                    </td>
                    <td>{r.vendor_name || '—'}</td>
                    <td>{r.invoice_no || '—'}</td>
                    <td>{formatDisplayDate(r.invoice_date)}</td>
                    <td>{r.items.length}</td>
                    <td className="nowrap">{approvalAmount(r.grand_total, r.currency)}</td>
                    <td>
                      <StatusBadge status={r.status} />
                    </td>
                    <td className="nowrap">
                      {formatDisplayDateTime(r.created_at)} · {r.uploaded_by}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
