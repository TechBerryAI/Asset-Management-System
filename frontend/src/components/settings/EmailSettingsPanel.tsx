import { useEffect, useState } from 'react';
import { api } from '../../api/client';
import { useNotice } from '../../notice/NoticeContext';
import type { EmailTemplateRow, OutboxEmail, SmtpSettings } from '../../types';
import { EmailHistory } from '../VendorEmail';

/** SMTP account, email templates and the outbox (plan item 3). Admins only. */
export default function EmailSettingsPanel() {
  return (
    <>
      <SmtpPanel />
      <TemplatesPanel />
      <OutboxPanel />
    </>
  );
}

function SmtpPanel() {
  const { notify } = useNotice();
  const [smtp, setSmtp] = useState<SmtpSettings | null>(null);
  const [error, setError] = useState('');
  const [testTo, setTestTo] = useState('');
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api<SmtpSettings>('/api/settings/smtp')
      .then(setSmtp)
      .catch((err) => setError(err instanceof Error ? err.message : 'Could not load'));
  }, []);

  async function save() {
    if (!smtp) return;
    setBusy(true);
    setError('');
    try {
      const { password_set: _ignored, ...body } = smtp;
      setSmtp(await api<SmtpSettings>('/api/settings/smtp', { method: 'PUT', body: JSON.stringify(body) }));
      notify('Email settings saved.');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not save');
    } finally {
      setBusy(false);
    }
  }

  async function test() {
    setBusy(true);
    setError('');
    try {
      const result = await api<{ ok: boolean; error: string | null }>('/api/settings/smtp/test', {
        method: 'POST',
        body: JSON.stringify({ to: testTo }),
      });
      if (result.ok) notify(`Test email sent to ${testTo}.`);
      else setError(`Test email failed: ${result.error}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Test failed');
    } finally {
      setBusy(false);
    }
  }

  const field = (key: keyof SmtpSettings, label: string, type = 'text') => (
    <label key={key}>
      {label}
      <input
        type={type}
        value={String(smtp?.[key] ?? '')}
        onChange={(e) =>
          setSmtp((s) => (s ? { ...s, [key]: type === 'number' ? Number(e.target.value) : e.target.value } : s))
        }
      />
    </label>
  );

  return (
    <section className="panel">
      <h2>Email (SMTP)</h2>
      <p className="muted">
        Vendor repair requests, quotation requests, reminders and alerts are sent through this account. The password
        is never stored here: set <code>SMTP_PASSWORD</code> in <code>backend/.env</code> on the server.
      </p>
      {error ? <div className="alert error">{error}</div> : null}
      {!smtp ? (
        <p className="muted">Loading…</p>
      ) : (
        <>
          <div className="form-grid">
            {field('host', 'SMTP host')}
            {field('port', 'Port', 'number')}
            <label className="checkbox">
              <input
                type="checkbox"
                checked={smtp.use_tls}
                onChange={(e) => setSmtp({ ...smtp, use_tls: e.target.checked })}
              />
              Use TLS (STARTTLS)
            </label>
            {field('username', 'Username')}
            {field('from_address', 'Sender address')}
            {field('from_name', 'Sender name')}
            {field('company_name', 'Company name (signature)')}
            {field('it_admin_email', 'IT admin email (vendor no-reply escalations only)')}
            {field('default_reply_days', 'Days to wait for a vendor reply', 'number')}
            {field('max_reminders', 'Reminders before escalating', 'number')}
          </div>
          <p className={smtp.password_set ? 'muted' : 'alert warning'}>
            {smtp.password_set ? 'SMTP password is set on the server.' : 'SMTP_PASSWORD is not set on the server yet.'}
          </p>
          <div className="form-actions">
            <button type="button" className="btn primary" disabled={busy} onClick={() => void save()}>
              Save email settings
            </button>
            <input
              className="inline-input"
              type="email"
              placeholder="Send a test email to…"
              aria-label="Test email address"
              value={testTo}
              onChange={(e) => setTestTo(e.target.value)}
            />
            <button type="button" className="btn" disabled={busy || !testTo} onClick={() => void test()}>
              Send test email
            </button>
          </div>
        </>
      )}
    </section>
  );
}

function TemplatesPanel() {
  const { notify } = useNotice();
  const [rows, setRows] = useState<EmailTemplateRow[]>([]);
  const [open, setOpen] = useState<EmailTemplateRow | null>(null);
  const [error, setError] = useState('');

  function load() {
    api<EmailTemplateRow[]>('/api/email/templates')
      .then(setRows)
      .catch((err) => setError(err instanceof Error ? err.message : 'Could not load templates'));
  }
  useEffect(load, []);

  async function save(reset = false) {
    if (!open) return;
    setError('');
    try {
      const saved = reset
        ? await api<EmailTemplateRow>(`/api/email/templates/${open.code}/reset`, { method: 'POST' })
        : await api<EmailTemplateRow>(`/api/email/templates/${open.code}`, {
            method: 'PUT',
            body: JSON.stringify({ subject: open.subject, body: open.body, active: open.active }),
          });
      setOpen(saved);
      load();
      notify(reset ? 'Template reset to the built-in text.' : 'Template saved.');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not save');
    }
  }

  return (
    <section className="panel">
      <h2>Email templates</h2>
      {error ? <div className="alert error">{error}</div> : null}
      <div className="template-layout">
        <ul className="template-list">
          {rows.map((t) => (
            <li key={t.code}>
              <button
                type="button"
                className={`link-btn${open?.code === t.code ? ' is-active' : ''}`}
                onClick={() => setOpen(t)}
              >
                {t.name}
              </button>
              {t.customized ? <small className="muted"> · edited</small> : null}
              {!t.active ? <small className="muted"> · off</small> : null}
            </li>
          ))}
        </ul>
        {open ? (
          <div className="template-editor">
            <label>
              Subject
              <input value={open.subject} onChange={(e) => setOpen({ ...open, subject: e.target.value })} />
            </label>
            <label>
              Body
              <textarea rows={12} value={open.body} onChange={(e) => setOpen({ ...open, body: e.target.value })} />
            </label>
            <label className="checkbox">
              <input type="checkbox" checked={open.active} onChange={(e) => setOpen({ ...open, active: e.target.checked })} />
              In use
            </label>
            <p className="muted">
              Placeholders: {open.placeholders.map((p) => `{{${p}}}`).join(' ')}. Keep {'{{reference}}'} in the subject
              so replies match the record.
            </p>
            <div className="form-actions">
              <button type="button" className="btn primary" onClick={() => void save()}>
                Save template
              </button>
              {open.customized ? (
                <button type="button" className="btn" onClick={() => void save(true)}>
                  Reset to built-in
                </button>
              ) : null}
            </div>
          </div>
        ) : (
          <p className="muted">Choose a template to edit it.</p>
        )}
      </div>
    </section>
  );
}

function OutboxPanel() {
  const [status, setStatus] = useState('FAILED');
  const [rows, setRows] = useState<OutboxEmail[] | null>(null);

  function load() {
    setRows(null);
    api<OutboxEmail[]>(`/api/email/outbox${status ? `?status=${status}` : ''}`)
      .then(setRows)
      .catch(() => setRows([]));
  }
  // Reload when the filter changes.
  // oxlint-disable-next-line react-hooks/exhaustive-deps
  useEffect(load, [status]);

  return (
    <section className="panel">
      <div className="panel-toolbar">
        <h2>Outbox</h2>
        <select value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Show emails">
          <option value="FAILED">Failed</option>
          <option value="QUEUED">Waiting to send</option>
          <option value="SENT">Sent</option>
          <option value="">All</option>
        </select>
      </div>
      {rows === null ? <p className="muted">Loading…</p> : <EmailHistory emails={rows} canAct onChanged={load} />}
    </section>
  );
}
