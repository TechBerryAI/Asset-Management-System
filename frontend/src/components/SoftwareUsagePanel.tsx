import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { api } from '../api/client';
import { formatMoney, todayIsoDate } from '../format';
import { useNotice } from '../notice/NoticeContext';
import { useSilentRefresh } from '../refresh/useSilentRefresh';
import { monthName } from '../softwareUsage';
import type { SoftwareUsageEntry } from '../types';
import ConfirmDialog from './ConfirmDialog';

type Props = {
  subscriptionId: number;
  planName: string;
  currency: string;
  /** The plan's start date (YYYY-MM-DD): usage cannot be recorded before its month. */
  startDate: string;
  /** Write access to Software and a plan that is not archived. */
  canEdit: boolean;
  /** Called after a month is saved or removed so the page can reload the plan. */
  onChanged?: () => void;
};

/**
 * What a usage-based plan (API, pay as you go) was billed in each month. IT Admin and Operations
 * type the figure from the vendor's invoice; AI spend reads these entries. Everyone else with
 * Software access sees them read only.
 */
export default function SoftwareUsagePanel({ subscriptionId, planName, currency, startDate, canEdit, onChanged }: Props) {
  const { notify } = useNotice();
  const thisMonth = todayIsoDate().slice(0, 7);
  const [entries, setEntries] = useState<SoftwareUsageEntry[] | null>(null);
  const [error, setError] = useState('');
  const [month, setMonth] = useState(thisMonth);
  const [amount, setAmount] = useState('');
  const [note, setNote] = useState('');
  const [saving, setSaving] = useState(false);
  const [pendingRemoval, setPendingRemoval] = useState<SoftwareUsageEntry | null>(null);
  const [removing, setRemoving] = useState(false);

  const load = useCallback(async () => {
    setEntries(await api<SoftwareUsageEntry[]>(`/api/software/subscriptions/${subscriptionId}/usage`));
  }, [subscriptionId]);

  useEffect(() => {
    setEntries(null);
    setMonth(thisMonth);
    setAmount('');
    setNote('');
    setError('');
    load().catch((err) => setError(err instanceof Error ? err.message : 'Could not load usage'));
  }, [load, thisMonth]);

  useSilentRefresh(() => {
    if (saving || removing || pendingRemoval) return;
    return load().catch(() => undefined);
  });

  const existing = entries?.find((e) => e.month === month);

  function edit(entry: SoftwareUsageEntry) {
    setMonth(entry.month);
    setAmount(String(Number(entry.amount)));
    setNote(entry.note ?? '');
    setError('');
  }

  async function save(e: FormEvent) {
    e.preventDefault();
    setError('');
    if (!month) {
      setError('Choose the month.');
      return;
    }
    if (amount.trim() === '' || Number(amount) < 0) {
      setError('Enter the amount billed. It cannot be negative.');
      return;
    }
    setSaving(true);
    try {
      await api(`/api/software/subscriptions/${subscriptionId}/usage/${month}`, {
        method: 'PUT',
        body: JSON.stringify({ amount: amount.trim(), currency, note: note.trim() || null }),
      });
      notify(`${existing ? 'Corrected' : 'Recorded'} ${monthName(month)} usage for ${planName}.`);
      setAmount('');
      setNote('');
      await load();
      onChanged?.();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not save usage');
    } finally {
      setSaving(false);
    }
  }

  async function remove() {
    if (!pendingRemoval) return;
    const entry = pendingRemoval;
    setRemoving(true);
    try {
      await api(`/api/software/subscriptions/${subscriptionId}/usage/${entry.month}`, { method: 'DELETE' });
      notify(`Removed ${monthName(entry.month)} usage from ${planName}.`);
      setPendingRemoval(null);
      await load();
      onChanged?.();
    } catch (err) {
      setPendingRemoval(null);
      setError(err instanceof Error ? err.message : 'Could not remove usage');
    } finally {
      setRemoving(false);
    }
  }

  return (
    <section className="panel" aria-label="Monthly usage" id="usage">
      <div className="panel-toolbar">
        <h2>Monthly usage</h2>
      </div>
      <p className="muted">
        What {planName} was billed each month, in {currency}. AI spend reads these figures. A fixed monthly fee belongs on
        its own plan.
      </p>
      {error ? <div className="alert error">{error}</div> : null}

      {canEdit ? (
        <form className="form-grid" onSubmit={(e) => void save(e)}>
          <label>
            Month
            <input
              type="month"
              value={month}
              min={startDate.slice(0, 7)}
              max={thisMonth}
              onChange={(e) => setMonth(e.target.value)}
              required
            />
          </label>
          <label>
            {`Amount billed (${currency})`}
            <input
              type="number"
              inputMode="decimal"
              min="0"
              step="0.01"
              value={amount}
              onChange={(e) => setAmount(e.target.value)}
              required
            />
          </label>
          <label className="full">
            Note (optional)
            <input
              value={note}
              maxLength={500}
              placeholder="e.g. invoice number"
              onChange={(e) => setNote(e.target.value)}
            />
          </label>
          <p className="muted full">
            {existing
              ? `${monthName(month)} already has ${formatMoney(currency, existing.amount)}. Saving replaces it, and the change is kept in the history.`
              : 'Saving a month that is already listed corrects it, and the change is kept in the history.'}
          </p>
          <div className="form-actions">
            <button className="btn primary" type="submit" disabled={saving}>
              {saving ? 'Saving…' : existing ? 'Correct month' : 'Save month'}
            </button>
          </div>
        </form>
      ) : (
        <p className="muted">Only IT Admin and Operations can record usage. You can see what has been recorded.</p>
      )}

      {entries === null ? (
        <p className="muted">Loading…</p>
      ) : entries.length === 0 ? (
        <p className="muted">No usage recorded yet.</p>
      ) : (
        <div className="table-scroll">
          <table>
            <thead>
              <tr>
                <th>Month</th>
                <th>Amount</th>
                <th>Note</th>
                <th>Recorded by</th>
                {canEdit ? <th>Actions</th> : null}
              </tr>
            </thead>
            <tbody>
              {entries.map((entry) => (
                <tr key={entry.id}>
                  <td>{monthName(entry.month)}</td>
                  <td>{formatMoney(entry.currency, entry.amount)}</td>
                  <td>{entry.note || '—'}</td>
                  <td>{entry.recorded_by || '—'}</td>
                  {canEdit ? (
                    <td>
                      <button type="button" className="btn compact" onClick={() => edit(entry)} aria-label={`Edit ${monthName(entry.month)}`}>
                        Edit
                      </button>{' '}
                      <button
                        type="button"
                        className="btn compact danger"
                        onClick={() => setPendingRemoval(entry)}
                        aria-label={`Remove ${monthName(entry.month)}`}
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
      )}

      {pendingRemoval ? (
        <ConfirmDialog
          title="Remove this month's usage?"
          confirmLabel="Remove usage"
          busyLabel="Removing…"
          busy={removing}
          onConfirm={() => void remove()}
          onCancel={() => setPendingRemoval(null)}
        >
          Remove the {monthName(pendingRemoval.month)} usage of {formatMoney(pendingRemoval.currency, pendingRemoval.amount)} from{' '}
          <strong>{planName}</strong>? AI spend will no longer count it. The removal stays in the history.
        </ConfirmDialog>
      ) : null}
    </section>
  );
}
