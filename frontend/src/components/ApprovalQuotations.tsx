import { useEffect, useState, type FormEvent } from 'react';
import { api } from '../api/client';
import { approvalAmount } from '../approvalFormat';
import { useAuth } from '../auth/AuthContext';
import { formatDisplayDate, formatIstDateTime } from '../format';
import { useNotice } from '../notice/NoticeContext';
import type { ApprovalRequestRow, Vendor } from '../types';

/**
 * Purchases: IT asks vendors for quotations, records what comes back and recommends one.
 * The approvers decide on that quotation. After approval IT places the order here.
 */
export default function ApprovalQuotations({
  req,
  onChange,
}: {
  req: ApprovalRequestRow;
  onChange: (row: ApprovalRequestRow) => void;
}) {
  const { canRead } = useAuth();
  const { notify } = useNotice();
  const [vendors, setVendors] = useState<Vendor[]>([]);
  const [vendorId, setVendorId] = useState('');
  const [vendorName, setVendorName] = useState('');
  const [amount, setAmount] = useState('');
  const [validUntil, setValidUntil] = useState('');
  const [deliveryDays, setDeliveryDays] = useState('');
  const [notes, setNotes] = useState('');
  const [poNumber, setPoNumber] = useState('');
  const [poNote, setPoNote] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    if (!req.can_quote || !canRead('vendors')) return;
    api<Vendor[]>('/api/vendors')
      .then((rows) => setVendors(rows.filter((v) => v.status === 'Active')))
      .catch(() => setVendors([]));
  }, [req.can_quote, canRead]);

  const chosen = req.quotations.find((q) => q.selected) ?? null;
  const base = `/api/approvals/${req.id}`;

  async function call(path: string, init: RequestInit | undefined, done: string) {
    setBusy(true);
    setError('');
    try {
      const row = await api<ApprovalRequestRow>(path, init);
      onChange(row);
      notify(done);
      return true;
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed');
      return false;
    } finally {
      setBusy(false);
    }
  }

  async function add(e: FormEvent) {
    e.preventDefault();
    const ok = await call(
      `${base}/quotations`,
      {
        method: 'POST',
        body: JSON.stringify({
          vendor_id: vendorId ? Number(vendorId) : null,
          vendor_name: vendorId ? null : vendorName.trim() || null,
          amount,
          valid_until: validUntil || null,
          delivery_days: deliveryDays ? Number(deliveryDays) : null,
          notes: notes.trim() || null,
        }),
      },
      'Quotation recorded.',
    );
    if (ok) {
      setVendorId('');
      setVendorName('');
      setAmount('');
      setValidUntil('');
      setDeliveryDays('');
      setNotes('');
    }
  }

  async function order(e: FormEvent) {
    e.preventDefault();
    await call(
      `${base}/order`,
      { method: 'POST', body: JSON.stringify({ order_reference: poNumber.trim(), note: poNote.trim() || null }) },
      `Order ${poNumber.trim()} placed and sent to the vendor.`,
    );
  }

  const asking = req.vendor_ids.length
    ? `Email a quotation request to the ${req.vendor_ids.length} vendor(s) chosen on this request`
    : 'No vendors were chosen on this request. Edit it to add vendors to ask';

  return (
    <>
      <section className="panel" id="quotations">
        <div className="panel-toolbar">
          <h2>Quotations</h2>
          <span className="muted">
            {req.quotations.length ? `${req.quotations.length} received` : 'None recorded yet'}
          </span>
        </div>
        {error ? <div className="alert error">{error}</div> : null}
        <p className="muted warranty-hint">
          {req.can_quote
            ? 'Ask the vendors for quotations, record each one here, and recommend one. The approvers decide on the recommended quotation.'
            : 'The approvers decide on the recommended quotation.'}
        </p>

        {req.can_quote ? (
          <div className="form-actions">
            <button
              type="button"
              className="btn"
              disabled={busy || !req.vendor_ids.length}
              title={asking}
              onClick={() =>
                void call(`${base}/quotation`, { method: 'POST' }, 'Quotation request emailed to the vendors.')
              }
            >
              {req.quotation_requested_at ? 'Email the vendors again' : 'Email quotation request to vendors'}
            </button>
            {req.quotation_requested_at ? (
              <span className="muted">Asked on {formatIstDateTime(req.quotation_requested_at)}</span>
            ) : null}
          </div>
        ) : null}

        {req.quotations.length > 0 ? (
          <div className="table-scroll">
            <table className="audit-table">
              <thead>
                <tr>
                  <th>Vendor</th>
                  <th>Amount</th>
                  <th>Valid until</th>
                  <th>Delivery</th>
                  <th>Notes</th>
                  <th>{req.can_quote ? 'Recommend' : 'Choice'}</th>
                  {req.can_quote ? <th aria-label="Remove" /> : null}
                </tr>
              </thead>
              <tbody>
                {req.quotations.map((q) => (
                  <tr key={q.id} className={q.selected ? 'quote-selected' : undefined}>
                    <td>{q.vendor_name}</td>
                    <td className="nowrap">{approvalAmount(q.amount, q.currency)}</td>
                    <td className="nowrap">{q.valid_until ? formatDisplayDate(q.valid_until) : '—'}</td>
                    <td className="nowrap">{q.delivery_days != null ? `${q.delivery_days} day(s)` : '—'}</td>
                    <td>{q.notes || '—'}</td>
                    <td>
                      {req.can_quote ? (
                        <label className="checkbox">
                          <input
                            type="radio"
                            name={`recommend-${req.id}`}
                            checked={q.selected}
                            disabled={busy}
                            aria-label={`Recommend ${q.vendor_name}`}
                            onChange={() => void call(`${base}/quotations/${q.id}/select`, { method: 'POST' }, `${q.vendor_name} recommended.`)}
                          />
                          {q.selected ? 'Recommended' : ''}
                        </label>
                      ) : q.selected ? (
                        <strong>Recommended</strong>
                      ) : (
                        '—'
                      )}
                    </td>
                    {req.can_quote ? (
                      <td>
                        <button
                          type="button"
                          className="btn compact"
                          disabled={busy}
                          aria-label={`Remove quotation from ${q.vendor_name}`}
                          onClick={() => void call(`${base}/quotations/${q.id}`, { method: 'DELETE' }, 'Quotation removed.')}
                        >
                          Remove
                        </button>
                      </td>
                    ) : null}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="muted">No quotation recorded yet.</p>
        )}
        {chosen ? (
          <p>
            Recommended: <strong>{chosen.vendor_name}</strong> at <strong>{approvalAmount(chosen.amount, chosen.currency)}</strong>
          </p>
        ) : null}

        {req.can_quote ? (
          <form className="form-grid" onSubmit={(e) => void add(e)}>
            <h3 className="full">Record a quotation</h3>
            {vendors.length ? (
              <label>
                Vendor
                <select value={vendorId} onChange={(e) => setVendorId(e.target.value)}>
                  <option value="">Other vendor (type the name)</option>
                  {vendors.map((v) => (
                    <option key={v.id} value={v.id}>
                      {v.name}
                    </option>
                  ))}
                </select>
              </label>
            ) : null}
            {!vendorId ? (
              <label>
                Vendor name
                <input value={vendorName} onChange={(e) => setVendorName(e.target.value)} required={!vendorId} maxLength={255} />
              </label>
            ) : null}
            <label>
              Quoted amount (total, ₹)
              <input type="number" min="0" step="0.01" value={amount} onChange={(e) => setAmount(e.target.value)} required />
            </label>
            <label>
              Valid until
              <input type="date" value={validUntil} onChange={(e) => setValidUntil(e.target.value)} />
            </label>
            <label>
              Delivery time (days)
              <input type="number" min="0" max="730" value={deliveryDays} onChange={(e) => setDeliveryDays(e.target.value)} />
            </label>
            <label className="full">
              Notes
              <input value={notes} onChange={(e) => setNotes(e.target.value)} placeholder="Taxes, warranty, payment terms" maxLength={2000} />
            </label>
            <div className="form-actions full">
              <button className="btn primary" disabled={busy}>
                Add quotation
              </button>
            </div>
          </form>
        ) : null}
      </section>

      {req.request_type === 'PROCUREMENT' ? (
        req.status === 'APPROVED' || req.status === 'COMPLETED' ? (
          <section className="panel" id="order">
            <h2>Order</h2>
            {req.order_placed_at ? (
              <dl className="detail-list">
                <div>
                  <dt>Order (PO) number</dt>
                  <dd>{req.order_reference}</dd>
                </div>
                <div>
                  <dt>Placed with</dt>
                  <dd>{req.order_vendor_name || chosen?.vendor_name || '—'}</dd>
                </div>
                <div>
                  <dt>Placed</dt>
                  <dd>
                    {formatIstDateTime(req.order_placed_at)}
                    {req.ordered_by ? ` · ${req.ordered_by}` : ''}
                  </dd>
                </div>
                {req.order_note ? (
                  <div>
                    <dt>Note</dt>
                    <dd>{req.order_note}</dd>
                  </div>
                ) : null}
              </dl>
            ) : req.can_order ? (
              <form className="form-grid" onSubmit={(e) => void order(e)}>
                <p className="muted full">
                  Approved. Send the requirement to {chosen ? <strong>{chosen.vendor_name}</strong> : 'the vendor'} and record
                  the order. They receive an email with the item, quantity and the agreed amount.
                </p>
                <label>
                  Order (PO) number
                  <input value={poNumber} onChange={(e) => setPoNumber(e.target.value)} required maxLength={60} />
                </label>
                <label>
                  Note to record (optional)
                  <input value={poNote} onChange={(e) => setPoNote(e.target.value)} placeholder="Delivery date, address" maxLength={2000} />
                </label>
                <div className="form-actions full">
                  <button className="btn primary" disabled={busy || !poNumber.trim()}>
                    Place order and send to vendor
                  </button>
                </div>
              </form>
            ) : (
              <p className="muted">Approved. Only an Admin or IT Admin places the order with the vendor.</p>
            )}
          </section>
        ) : null
      ) : null}
    </>
  );
}
