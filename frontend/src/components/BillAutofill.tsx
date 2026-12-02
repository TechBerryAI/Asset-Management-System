import { useRef, useState, type DragEvent } from 'react';
import { api, fetchAuthorizedBlob, triggerBlobDownload } from '../api/client';
import { AttachmentPreview, type PreviewState } from './AttachmentDropzone';
import { IconUpload } from './icons';

export type BillResult = {
  method: string;
  error: string | null;
  fields: Record<string, string | number | null>;
  specs: Record<string, string>;
  notes: string[];
  unit_count: number;
  invoice_no: string | null;
  vendor_name: string | null;
};

/** One field of the Add asset form for the chosen type, as a bill can carry it. */
export type BillField = { key: string; label: string; group: string; required?: boolean; hint?: string };

const MAX_BYTES = 10 * 1024 * 1024;
const ACCEPT = '.pdf,.jpg,.jpeg,.png,.webp,application/pdf,image/jpeg,image/png,image/webp';
const OK_EXT = /\.(pdf|jpe?g|png|webp)$/i;

const FIELD_LABELS: Record<string, string> = {
  vendor_id: 'Vendor',
  brand: 'Brand',
  model: 'Model',
  serial_number: 'Serial number',
  purchase_date: 'Purchase date',
  purchase_cost: 'Purchase cost',
  warranty_months: 'Warranty',
};
const SPEC_LABELS: Record<string, string> = {
  processor: 'Processor',
  generation: 'Generation',
  ram: 'RAM',
  storage: 'Storage',
  storage_type: 'Storage type',
};

/**
 * Upload the vendor's bill inside the Add asset form. The bill is read (PDF text or OCR)
 * and the form's fields are filled for the person to check, complete and register.
 * The bill is attached to the asset when it is registered.
 */
export default function BillAutofill({
  assetTypeId,
  fields,
  onResult,
}: {
  assetTypeId: number;
  fields: BillField[];
  onResult: (file: File, result: BillResult) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [result, setResult] = useState<{ name: string; data: BillResult; file: File } | null>(null);
  // The file chosen, set the moment it is picked so it can be viewed while it is being read.
  const [chosen, setChosen] = useState<File | null>(null);
  const [preview, setPreview] = useState<(PreviewState & { blob: Blob }) | null>(null);
  const [loadingFormat, setLoadingFormat] = useState(false);
  const [over, setOver] = useState(false);
  const input = useRef<HTMLInputElement>(null);

  async function read(file: File | undefined) {
    if (!file) return;
    setError('');
    if (!(file.type === 'application/pdf' || file.type.startsWith('image/')) && !OK_EXT.test(file.name)) {
      setError(`${file.name} must be a PDF, JPG, PNG or WEBP file.`);
      return;
    }
    if (file.size > MAX_BYTES) {
      setError(`${file.name} is larger than 10 MB.`);
      return;
    }
    setChosen(file);
    setBusy(true);
    try {
      const body = new FormData();
      body.append('file', file);
      body.append('asset_type_id', String(assetTypeId));
      // The form's own labels: a bill that follows the bill format is read label by label.
      body.append('fields', JSON.stringify(fields.map(({ key, label }) => ({ key, label }))));
      const data = await api<BillResult>('/api/invoice-imports/autofill', { method: 'POST', body });
      setResult({ name: file.name, data, file });
      if (!data.error) onResult(file, data);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not read the bill');
    } finally {
      setBusy(false);
    }
  }

  function show(blob: Blob, name: string, contentType: string) {
    setPreview((current) => {
      if (current) URL.revokeObjectURL(current.url);
      return { name, url: URL.createObjectURL(blob), contentType, blob };
    });
  }

  // The uploaded bill, shown here so it can be read next to the filled form.
  function openBill() {
    if (chosen) show(chosen, chosen.name, chosen.type || 'application/octet-stream');
  }

  function closeBill() {
    setPreview((current) => {
      if (current) URL.revokeObjectURL(current.url);
      return null;
    });
  }

  // The bill format for this type: the PDF to send to the vendor, viewable here.
  async function openFormat() {
    setError('');
    setLoadingFormat(true);
    try {
      const blob = await fetchAuthorizedBlob('/api/invoice-imports/requirement-form', {
        method: 'POST',
        json: { asset_type_id: assetTypeId, fields },
      });
      show(blob, 'bill-format.pdf', 'application/pdf');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not load the bill format');
    } finally {
      setLoadingFormat(false);
    }
  }

  function onDrop(e: DragEvent<HTMLDivElement>) {
    e.preventDefault();
    setOver(false);
    void read(e.dataTransfer.files[0]);
  }

  const data = result?.data;
  const labelOf = (key: string) => fields.find((f) => f.key === key)?.label ?? FIELD_LABELS[key] ?? SPEC_LABELS[key] ?? key;
  const filledNames = data ? [...Object.keys(data.fields).map(labelOf), ...Object.keys(data.specs).map(labelOf)] : [];

  return (
    <div className="full bill-autofill">
      <div
        className={`bill-drop${over ? ' is-over' : ''}${busy ? ' is-busy' : ''}`}
        onDragOver={(e) => {
          e.preventDefault();
          setOver(true);
        }}
        onDragLeave={() => setOver(false)}
        onDrop={onDrop}
      >
        <span className="bill-drop-icon" aria-hidden="true">
          <IconUpload />
        </span>
        <div className="bill-drop-text">
          <strong>{busy ? 'Reading the bill…' : 'Upload the bill to fill this form'}</strong>
          <span className="muted">
            PDF or photo of the vendor bill. The details are read for you to check; you can still type everything
            yourself. Send the vendor the Bill format so the bill matches this form.
          </span>
        </div>
        <div className="bill-drop-actions">
          <button type="button" className="btn primary" disabled={busy} onClick={() => input.current?.click()}>
            {busy ? 'Reading…' : result ? 'Upload another bill' : 'Upload bill'}
          </button>
          {chosen ? (
          <button
            type="button"
            className="btn"
            title="Open the uploaded bill here"
            onClick={openBill}
          >
            View bill
          </button>
          ) : null}
          <button
            type="button"
            className="btn"
            disabled={loadingFormat}
            title="See the bill format for this asset type"
            onClick={() => void openFormat()}
          >
            {loadingFormat ? 'Loading…' : 'View bill format'}
          </button>
        </div>
        <input
          ref={input}
          type="file"
          hidden
          accept={ACCEPT}
          aria-label="Upload bill"
          onChange={(e) => {
            void read(e.target.files?.[0]);
            e.target.value = '';
          }}
        />
      </div>
      {error ? <div className="alert error">{error}</div> : null}
      <AttachmentPreview
        preview={preview}
        onClose={closeBill}
        onDownload={() => preview && triggerBlobDownload(preview.blob, preview.name)}
      />
      {data?.error ? <div className="alert warning">{data.error}</div> : null}
      {data && !data.error ? (
        <div className="bill-result" role="status">
          <strong>
            {filledNames.length
              ? `Filled from ${result?.name}: ${filledNames.join(', ')}.`
              : `Nothing could be matched on ${result?.name}.`}
          </strong>
          <span className="muted">
            {data.method.includes('ocr') ? 'Read with OCR. ' : 'Read from the PDF text. '}
            Check every highlighted value, complete the rest of the form, then register the asset. The bill is attached
            automatically.
          </span>
          {data.notes.map((note) => (
            <span key={note} className="bill-note">
              {note}
            </span>
          ))}
        </div>
      ) : null}
    </div>
  );
}
