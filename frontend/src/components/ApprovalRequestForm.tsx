import { useEffect, useState, type FormEvent } from 'react';
import { api } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import { assetSelectLabel } from '../format';
import type { ApprovalRequestRow, ApprovalType, AssetListItem, Vendor } from '../types';
import SearchableSelect from './SearchableSelect';
import { TYPE_LABELS } from '../approvalFormat';

const MAX_FILE_BYTES = 10 * 1024 * 1024;

/**
 * Raise or edit an approval request (plan item 9). New requests can be saved as a
 * draft or submitted straight away; supporting documents are uploaded before submitting.
 */
export default function ApprovalRequestForm({
  initial,
  defaults,
  onClose,
  onSaved,
}: {
  initial?: ApprovalRequestRow | null;
  defaults?: { request_type?: ApprovalType; asset_id?: number };
  onClose: () => void;
  onSaved: (row: ApprovalRequestRow) => void;
}) {
  const { canRead, isAdmin, isItAdmin } = useAuth();
  const editing = Boolean(initial);
  // Admin or IT Admin raises a Procurement request (the server refuses anyone else). A replacement needs no approval.
  const canRaiseProcurement = isAdmin || isItAdmin;
  const allowedTypes = (Object.keys(TYPE_LABELS) as ApprovalType[]).filter(
    (t) => t !== 'REPLACEMENT' && (t !== 'PROCUREMENT' || canRaiseProcurement),
  );
  const [type, setType] = useState<ApprovalType>(() => {
    const wanted = initial?.request_type ?? defaults?.request_type ?? 'PROCUREMENT';
    return initial || allowedTypes.includes(wanted) ? wanted : allowedTypes[0];
  });
  const [assetId, setAssetId] = useState(String(initial?.asset_id ?? defaults?.asset_id ?? ''));
  const [vendorIds, setVendorIds] = useState<number[]>(initial?.vendor_ids ?? []);
  const [assets, setAssets] = useState<AssetListItem[]>([]);
  const [vendors, setVendors] = useState<Vendor[]>([]);
  const [files, setFiles] = useState<File[]>([]);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (canRead('assets')) {
      api<AssetListItem[]>('/api/assets')
        .then((rows) => setAssets(rows.filter((a) => a.status !== 'DUMPED')))
        .catch(() => setAssets([]));
    }
    if (canRead('vendors')) {
      api<Vendor[]>('/api/vendors')
        .then((rows) => setVendors(rows.filter((v) => v.status === 'Active')))
        .catch(() => setVendors([]));
    }
  }, [canRead]);

  const needsAsset = type === 'DISPOSAL';
  const isPurchase = type === 'PROCUREMENT';

  function pickFiles(list: FileList | null) {
    const chosen = Array.from(list ?? []);
    const tooBig = chosen.find((f) => f.size > MAX_FILE_BYTES);
    if (tooBig) {
      setError(`${tooBig.name} is larger than 10 MB.`);
      return;
    }
    setError('');
    setFiles(chosen);
  }

  async function save(e: FormEvent<HTMLFormElement>, submit: boolean) {
    e.preventDefault();
    const form = (e.currentTarget as HTMLFormElement) ?? null;
    const fd = new FormData(form);
    const text = (key: string) => String(fd.get(key) ?? '').trim();
    const body = {
      title: text('title'),
      details: text('details') || null,
      asset_id: assetId ? Number(assetId) : null,
      item_description: isPurchase ? text('item_description') || null : null,
      specifications: isPurchase ? text('specifications') || null : null,
      quantity: isPurchase && text('quantity') ? Number(text('quantity')) : null,
      estimated_cost: text('estimated_cost') || null,
      vendor_ids: isPurchase ? vendorIds : [],
    };
    if (needsAsset && !body.asset_id) return setError('Choose the asset.');
    setBusy(true);
    setError('');
    try {
      let row = editing
        ? await api<ApprovalRequestRow>(`/api/approvals/${initial!.id}`, { method: 'PUT', body: JSON.stringify(body) })
        : await api<ApprovalRequestRow>('/api/approvals', {
            method: 'POST',
            body: JSON.stringify({ ...body, request_type: type, submit: false }),
          });
      for (const file of files) {
        const upload = new FormData();
        upload.set('file', file, file.name);
        row = await api<ApprovalRequestRow>(`/api/approvals/${row.id}/documents`, { method: 'POST', body: upload });
      }
      if (submit) {
        row = await api<ApprovalRequestRow>(`/api/approvals/${row.id}/submit`, { method: 'POST' });
      }
      onSaved(row);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not save the request');
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="modal-backdrop" onClick={() => !busy && onClose()}>
      <div
        className="modal email-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="approval-form-title"
        onClick={(e) => e.stopPropagation()}
      >
        <form
          onSubmit={(e) => {
            const submitter = (e.nativeEvent as SubmitEvent).submitter as HTMLButtonElement | null;
            void save(e, submitter?.value !== 'draft');
          }}
        >
          <h3 id="approval-form-title">{editing ? `Edit ${initial?.reference_no}` : 'New approval request'}</h3>
          {error ? <div className="alert error">{error}</div> : null}
          <label>
            Request type
            <select value={type} disabled={editing} onChange={(e) => setType(e.target.value as ApprovalType)}>
              {(Object.keys(TYPE_LABELS) as ApprovalType[])
                .filter((t) => t === type || allowedTypes.includes(t))
                .map((t) => (
                <option key={t} value={t}>
                  {TYPE_LABELS[t]}
                </option>
              ))}
            </select>
          </label>
          {!canRaiseProcurement && !editing ? (
            <p className="muted">Purchase (Procurement) requests are raised by Admin or IT Admin.</p>
          ) : null}
          <label>
            Title
            <input name="title" required minLength={3} maxLength={200} defaultValue={initial?.title ?? ''} />
          </label>
          <label>
            Reason
            <textarea name="details" rows={3} required defaultValue={initial?.details ?? ''} />
          </label>
          {type !== 'PROCUREMENT' ? (
            canRead('assets') ? (
              <label>
                Asset{needsAsset ? '' : ' (optional)'}
                <SearchableSelect
                  name="asset_id"
                  value={assetId}
                  placeholder="Select asset…"
                  options={assets.map((a) => ({ value: String(a.id), label: assetSelectLabel(a) }))}
                  onChange={setAssetId}
                />
              </label>
            ) : (
              <p className="muted">You need read access to Assets to choose an asset.</p>
            )
          ) : (
            <>
              <label>
                Item to buy
                <input name="item_description" required defaultValue={initial?.item_description ?? ''} />
              </label>
              <label>
                Specifications
                <textarea name="specifications" rows={2} defaultValue={initial?.specifications ?? ''} />
              </label>
              <label>
                Quantity
                <input name="quantity" type="number" min={1} required defaultValue={initial?.quantity ?? ''} />
              </label>
            </>
          )}
          <label>
            Estimated amount (₹) (optional){isPurchase ? ': the quotations decide the final amount' : ''}
            <input
              name="estimated_cost"
              type="number"
              min={0}
              step="0.01"
              defaultValue={initial?.estimated_cost ?? ''}
            />
          </label>
          {isPurchase && vendors.length ? (
            <fieldset className="email-to">
              <legend>Vendors to ask for quotations</legend>
              {vendors.map((v) => (
                <label key={v.id} className="checkbox">
                  <input
                    type="checkbox"
                    checked={vendorIds.includes(v.id)}
                    onChange={(e) =>
                      setVendorIds((cur) => (e.target.checked ? [...cur, v.id] : cur.filter((id) => id !== v.id)))
                    }
                  />
                  {v.name}
                </label>
              ))}
            </fieldset>
          ) : null}
          <label>
            Supporting documents (PDF, JPG or PNG, up to 10 MB each)
            <input type="file" multiple accept=".pdf,.jpg,.jpeg,.png" onChange={(e) => pickFiles(e.target.files)} />
          </label>
          <div className="form-actions">
            <button type="button" className="btn" onClick={onClose} disabled={busy}>
              Cancel
            </button>
            <button className="btn" value="draft" disabled={busy}>
              Save draft
            </button>
            <button className="btn primary" value="submit" disabled={busy}>
              {busy ? 'Saving…' : 'Submit for approval'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
