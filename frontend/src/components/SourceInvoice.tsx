import { Link } from 'react-router-dom';
import { useAuth } from '../auth/AuthContext';
import { formatDisplayDate } from '../format';
import type { SourceInvoice as SourceInvoiceType } from '../types';
import { IconDownload, IconEye, IconPdf } from './icons';

/**
 * The invoice an asset was registered from (Assets → Add asset → From an invoice PDF),
 * shown with the asset's purchase bills. Anyone who can see the asset sees which invoice
 * it came from; opening the PDF keeps the Invoices permission, as on the review screen.
 */
export default function SourceInvoice({
  invoice,
  onView,
  onDownload,
}: {
  invoice: SourceInvoiceType;
  onView: () => void;
  onDownload: () => void;
}) {
  const { canRead } = useAuth();
  const canOpen = canRead('invoices');
  const details = [invoice.vendor_name, invoice.invoice_date ? formatDisplayDate(invoice.invoice_date) : null, invoice.reference_no]
    .filter(Boolean)
    .join(' · ');
  return (
    <div className="source-invoice" aria-label="Original invoice">
      <div className="attachment-card-main">
        <div className="attachment-type-icon is-pdf">
          <IconPdf />
        </div>
        <div className="file-meta">
          <span className="file-name">Registered from invoice {invoice.invoice_no || invoice.reference_no}</span>
          <span className="attachment-meta">{details}</span>
        </div>
      </div>
      {canOpen ? (
        <div className="file-actions">
          <button type="button" className="btn compact" onClick={onView}>
            <IconEye />
            View invoice
          </button>
          <button type="button" className="btn compact" onClick={onDownload}>
            <IconDownload />
            Download
          </button>
          <Link className="btn compact" to={`/assets/invoices/${invoice.import_id}`}>
            Open the import
          </Link>
        </div>
      ) : (
        <span className="muted source-invoice-note">Opening the invoice PDF needs Invoices access.</span>
      )}
    </div>
  );
}
