import { useEffect, useState, type FormEvent } from 'react';
import { api } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import { formatIstDateTime } from '../format';
import { useNotice } from '../notice/NoticeContext';
import type { EmailDraft, OutboxEmail, Vendor } from '../types';

const STATUS_TEXT: Record<string, string> = {
  QUEUED: 'Queued',
  SENT: 'Sent',
  FAILED: 'Failed',
  CANCELLED: 'Cancelled',
};

export function EmailStatus({ email }: { email: OutboxEmail }) {
  const replied = email.replied_at ? ' · vendor replied' : email.escalated_at ? ' · escalated' : '';
  return (
    <span className={`badge email-${email.status.toLowerCase()}`}>
      {STATUS_TEXT[email.status] ?? email.status}
      {replied}
    </span>
  );
}

/** Emails about one repair or vendor, with retry and "vendor replied". */
export function EmailHistory({
  emails,
  canAct,
  onChanged,
}: {
  emails: OutboxEmail[];
  canAct: boolean;
  onChanged: () => void;
}) {
  const { notify } = useNotice();
  const [busy, setBusy] = useState<number | null>(null);
  const [error, setError] = useState('');

  async function act(email: OutboxEmail, action: 'retry' | 'replied' | 'cancel') {
    setBusy(email.id);
    setError('');
    try {
      const row = await api<OutboxEmail>(`/api/email/outbox/${email.id}/${action}`, { method: 'POST' });
      if (action === 'retry') notify(row.status === 'SENT' ? 'Email sent.' : `Still not sent: ${row.last_error ?? ''}`);
      if (action === 'replied') notify('Reply recorded. No more reminders will be sent.');
      onChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed');
    } finally {
      setBusy(null);
    }
  }

  if (!emails.length) return <p className="muted">No emails yet.</p>;
  return (
    <div className="email-history">
      {error ? <div className="alert error">{error}</div> : null}
      {emails.map((e) => (
        <details key={e.id} className="email-item">
          <summary>
            <EmailStatus email={e} />
            <span className="email-subject">{e.subject}</span>
            <small className="muted">
              {e.kind !== 'ORIGINAL' ? `${e.kind.toLowerCase()} · ` : ''}
              {formatIstDateTime(e.sent_at ?? e.created_at)}
            </small>
          </summary>
          <div className="email-body">
            <p className="muted">
              To {e.to_addrs}
              {e.cc_addrs ? ` · CC ${e.cc_addrs}` : ''}
              {e.attachment_file_ids.length ? ` · ${e.attachment_file_ids.length} attachment(s)` : ''}
              {e.created_by ? ` · by ${e.created_by}` : ''}
            </p>
            {e.last_error ? <div className="alert warning">Last error: {e.last_error}</div> : null}
            {e.expects_reply && e.kind === 'ORIGINAL' && e.status === 'SENT' && !e.replied_at ? (
              <p className="muted">
                {e.escalated_at
                  ? `No reply after ${e.reminder_count} reminder(s); escalated to the IT admin.`
                  : `Reminders sent: ${e.reminder_count}. Next check ${formatIstDateTime(e.next_reminder_at)}.`}
              </p>
            ) : null}
            <pre>{e.body}</pre>
            {canAct ? (
              <div className="form-actions">
                {e.status === 'FAILED' || e.status === 'QUEUED' ? (
                  <button type="button" className="btn compact" disabled={busy === e.id} onClick={() => void act(e, 'retry')}>
                    Retry now
                  </button>
                ) : null}
                {e.status === 'SENT' && e.expects_reply && !e.replied_at && e.kind === 'ORIGINAL' ? (
                  <button type="button" className="btn compact" disabled={busy === e.id} onClick={() => void act(e, 'replied')}>
                    Vendor replied
                  </button>
                ) : null}
              </div>
            ) : null}
          </div>
        </details>
      ))}
    </div>
  );
}

function splitList(value: string) {
  return value
    .split(/[,;]/)
    .map((v) => v.trim())
    .filter(Boolean);
}

/** Preview and send the repair request to the vendor (plan item 3). */
export function EmailVendorDialog({
  repairId,
  vendors,
  onClose,
  onSent,
}: {
  repairId: number;
  vendors: Vendor[];
  onClose: () => void;
  onSent: () => void;
}) {
  const { notify } = useNotice();
  const { canHandlePhotoEvidence } = useAuth();
  const [vendorId, setVendorId] = useState<string>('');
  const [draft, setDraft] = useState<EmailDraft | null>(null);
  const [to, setTo] = useState<string[]>([]);
  const [cc, setCc] = useState('');
  const [subject, setSubject] = useState('');
  const [body, setBody] = useState('');
  const [files, setFiles] = useState<number[]>([]);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const query = vendorId ? `?vendor_id=${vendorId}` : '';
    api<EmailDraft>(`/api/repairs/${repairId}/email-draft${query}`)
      .then((d) => {
        setDraft(d);
        if (!vendorId && d.vendor_id) setVendorId(String(d.vendor_id));
        setTo(d.to);
        setCc(d.cc.join(', '));
        setSubject(d.subject);
        setBody(d.body);
        setFiles(d.attachments.map((a) => a.id));
        setError('');
      })
      .catch((err) => setError(err instanceof Error ? err.message : 'Could not prepare the email'));
    // Reload the draft when the vendor changes.
    // oxlint-disable-next-line react-hooks/exhaustive-deps
  }, [repairId, vendorId]);

  async function send(e: FormEvent) {
    e.preventDefault();
    if (!vendorId) return setError('Choose the vendor.');
    if (!to.length) return setError('Choose at least one address.');
    setBusy(true);
    setError('');
    try {
      const row = await api<OutboxEmail>(`/api/repairs/${repairId}/email`, {
        method: 'POST',
        body: JSON.stringify({
          vendor_id: Number(vendorId),
          to,
          cc: splitList(cc),
          subject,
          body,
          attachment_file_ids: files,
        }),
      });
      notify(
        row.status === 'SENT'
          ? `Email sent to ${row.to_addrs}.`
          : `Email queued; it will be retried automatically (${row.last_error ?? 'mail server not reachable'}).`,
      );
      onSent();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not send');
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="modal-backdrop" onClick={() => !busy && onClose()}>
      <div className="modal email-modal" role="dialog" aria-modal="true" aria-labelledby="email-vendor-title" onClick={(e) => e.stopPropagation()}>
        <form onSubmit={send}>
          <h3 id="email-vendor-title">Email vendor {draft ? `· ${draft.reference_no}` : ''}</h3>
          {error ? <div className="alert error">{error}</div> : null}
          {draft && !draft.smtp_ready ? (
            <div className="alert warning">
              Email is not set up yet (Settings → Email). The message will be queued and sent once it is.
            </div>
          ) : null}
          <label>
            Vendor
            <select value={vendorId} onChange={(e) => setVendorId(e.target.value)} required>
              <option value="">Select vendor…</option>
              {vendors
                .filter((v) => v.status === 'Active')
                .map((v) => (
                  <option key={v.id} value={v.id}>
                    {v.name}
                  </option>
                ))}
            </select>
          </label>
          {draft ? (
            <>
              <fieldset className="email-to">
                <legend>To</legend>
                {draft.allowed_to.length === 0 ? (
                  <p className="muted">This vendor has no email address. Add one on the Vendors page.</p>
                ) : (
                  draft.allowed_to.map((addr) => (
                    <label key={addr} className="checkbox">
                      <input
                        type="checkbox"
                        checked={to.includes(addr)}
                        onChange={(e) => setTo((cur) => (e.target.checked ? [...cur, addr] : cur.filter((a) => a !== addr)))}
                      />
                      {addr}
                    </label>
                  ))
                )}
              </fieldset>
              <label>
                CC (vendor or company addresses)
                <input value={cc} onChange={(e) => setCc(e.target.value)} />
              </label>
              <label>
                Subject
                <input value={subject} onChange={(e) => setSubject(e.target.value)} required />
              </label>
              <label>
                Message
                <textarea rows={10} value={body} onChange={(e) => setBody(e.target.value)} required />
              </label>
              {draft.attachments.length ? (
                <fieldset className="email-to">
                  <legend>Attach condition photos</legend>
                  {draft.attachments.map((a) => (
                    <label key={a.id} className="checkbox">
                      <input
                        type="checkbox"
                        checked={files.includes(a.id)}
                        onChange={(e) => setFiles((cur) => (e.target.checked ? [...cur, a.id] : cur.filter((f) => f !== a.id)))}
                      />
                      {a.label || a.file_name}
                    </label>
                  ))}
                </fieldset>
              ) : (
                <p className="muted">
                  {canHandlePhotoEvidence
                    ? 'No condition-check photos for this repair to attach.'
                    : 'Condition photos are attached by an Admin or IT Admin. This email goes without them.'}
                </p>
              )}
            </>
          ) : !error ? (
            <p className="muted">Preparing the email…</p>
          ) : null}
          <div className="form-actions">
            <button type="button" className="btn" onClick={onClose} disabled={busy}>
              Cancel
            </button>
            <button className="btn primary" disabled={busy || !draft}>
              {busy ? 'Sending…' : 'Send email'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

const PURCHASE_TEMPLATES = [
  { code: 'QUOTATION_REQUEST', label: 'Quotation request' },
  { code: 'PURCHASE_ORDER', label: 'Purchase order' },
  { code: 'DELIVERY_FOLLOWUP', label: 'Delivery follow-up' },
];

/** Quotation request, purchase order or delivery follow-up to one or more vendors. */
export function PurchaseEmailDialog({
  vendors,
  onClose,
  defaults,
}: {
  vendors: Vendor[];
  onClose: () => void;
  defaults?: { item_description?: string; quantity?: number; related_type?: string; related_id?: number };
}) {
  const { notify } = useNotice();
  const [template, setTemplate] = useState('QUOTATION_REQUEST');
  const [chosen, setChosen] = useState<number[]>([]);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const active = vendors.filter((v) => v.status === 'Active');

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!chosen.length) return setError('Choose at least one vendor.');
    const fd = new FormData(e.currentTarget);
    const text = (key: string) => String(fd.get(key) ?? '').trim() || null;
    setBusy(true);
    setError('');
    try {
      const rows = await api<OutboxEmail[]>('/api/email/compose', {
        method: 'POST',
        body: JSON.stringify({
          template_code: template,
          vendor_ids: chosen,
          item_description: text('item_description'),
          specifications: text('specifications'),
          quantity: fd.get('quantity') ? Number(fd.get('quantity')) : null,
          required_by: text('required_by'),
          po_number: text('po_number'),
          unit_price: text('unit_price'),
          total: text('total'),
          promised_date: text('promised_date'),
          related_type: defaults?.related_type ?? null,
          related_id: defaults?.related_id ?? null,
        }),
      });
      const sent = rows.filter((r) => r.status === 'SENT').length;
      notify(`${sent} of ${rows.length} email(s) sent${sent < rows.length ? '; the rest will be retried' : ''}.`);
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not send');
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="modal-backdrop" onClick={() => !busy && onClose()}>
      <div className="modal email-modal" role="dialog" aria-modal="true" aria-labelledby="purchase-email-title" onClick={(e) => e.stopPropagation()}>
        <form onSubmit={submit}>
          <h3 id="purchase-email-title">Email vendors</h3>
          {error ? <div className="alert error">{error}</div> : null}
          <label>
            Email
            <select value={template} onChange={(e) => setTemplate(e.target.value)}>
              {PURCHASE_TEMPLATES.map((t) => (
                <option key={t.code} value={t.code}>
                  {t.label}
                </option>
              ))}
            </select>
          </label>
          <fieldset className="email-to">
            <legend>Vendors (sales email, or general email)</legend>
            {active.map((v) => (
              <label key={v.id} className="checkbox">
                <input
                  type="checkbox"
                  checked={chosen.includes(v.id)}
                  onChange={(e) => setChosen((cur) => (e.target.checked ? [...cur, v.id] : cur.filter((id) => id !== v.id)))}
                />
                {v.name}
                <small className="muted"> {v.sales_email || v.email || 'no email'}</small>
              </label>
            ))}
          </fieldset>
          <label>
            Item
            <input name="item_description" required defaultValue={defaults?.item_description ?? ''} />
          </label>
          {template === 'QUOTATION_REQUEST' ? (
            <label>
              Specifications
              <textarea name="specifications" rows={3} />
            </label>
          ) : null}
          <label>
            Quantity
            <input name="quantity" type="number" min={1} defaultValue={defaults?.quantity ?? ''} />
          </label>
          {template !== 'DELIVERY_FOLLOWUP' ? (
            <label>
              Required by
              <input name="required_by" placeholder="dd/mm/yyyy" />
            </label>
          ) : (
            <label>
              Promised delivery date
              <input name="promised_date" placeholder="dd/mm/yyyy" />
            </label>
          )}
          {template !== 'QUOTATION_REQUEST' ? (
            <label>
              PO number
              <input name="po_number" />
            </label>
          ) : null}
          {template === 'PURCHASE_ORDER' ? (
            <>
              <label>
                Unit price
                <input name="unit_price" />
              </label>
              <label>
                Total
                <input name="total" />
              </label>
            </>
          ) : null}
          <div className="form-actions">
            <button type="button" className="btn" onClick={onClose} disabled={busy}>
              Cancel
            </button>
            <button className="btn primary" disabled={busy}>
              {busy ? 'Sending…' : 'Send'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
