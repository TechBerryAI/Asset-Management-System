import { useEffect, useState } from 'react';
import { api } from '../../api/client';
import { TYPE_LABELS } from '../../approvalFormat';
import { formatIstDateTime } from '../../format';
import { useNotice } from '../../notice/NoticeContext';
import type {
  ApprovalConfigChange,
  ApprovalRuleRow,
  ApprovalRuleStep,
  ApprovalSettings,
  ApprovalType,
  ApproverOption,
} from '../../types';

// A replacement needs no approval, so it has no chain.
const TYPES: ApprovalType[] = ['PROCUREMENT', 'DISPOSAL', 'OTHER'];
const newStep = (label = ''): ApprovalRuleStep => ({ label, approver_user_ids: [], time_limit_days: 2 });
/** A purchase is decided by Operations first, then Accounts. */
const purchaseSteps = () => [newStep('Operations approval'), newStep('Accounts approval')];

function PeoplePicker({
  stepName,
  people,
  value,
  onChange,
}: {
  stepName: string;
  people: ApproverOption[];
  value: number[];
  onChange: (ids: number[]) => void;
}) {
  const chosen = people.filter((p) => value.includes(p.id)).map((p) => p.name);
  return (
    <details className="people-picker">
      <summary>Approvers: {chosen.length ? chosen.join(', ') : 'none chosen yet'}</summary>
      <div className="people-options" role="group" aria-label={`Approvers for ${stepName}`}>
        {people.map((p) => {
          const picked = value.includes(p.id);
          return (
            <label key={p.id} className="checkbox">
              <input
                type="checkbox"
                checked={picked}
                disabled={!p.can_approve && !picked}
                onChange={(e) => onChange(e.target.checked ? [...value, p.id] : value.filter((id) => id !== p.id))}
              />
              {p.name} <small className="muted">{p.department ?? p.role}</small>
              {!p.can_approve ? <small className="muted"> · needs write access to Approvals</small> : null}
            </label>
          );
        })}
      </div>
    </details>
  );
}

/**
 * Who approves (plan item 9). One chain per kind of request; each stage names the people who can decide
 * it. All of them can act at once and the first to act decides. A request cannot be sent without a chain.
 */
export default function ApprovalRulesPanel() {
  const { notify } = useNotice();
  const [rules, setRules] = useState<ApprovalRuleRow[] | null>(null);
  const [people, setPeople] = useState<ApproverOption[]>([]);
  const [settings, setSettings] = useState<ApprovalSettings | null>(null);
  const [changes, setChanges] = useState<ApprovalConfigChange[]>([]);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  async function loadChanges() {
    setChanges(await api<ApprovalConfigChange[]>('/api/approvals/config-history').catch(() => []));
  }

  useEffect(() => {
    Promise.all([
      api<ApprovalRuleRow[]>('/api/approvals/rules'),
      api<ApproverOption[]>('/api/approvals/approvers'),
      api<ApprovalSettings>('/api/settings/approvals'),
    ])
      .then(([r, p, s]) => {
        setRules(r);
        setPeople(p);
        setSettings(s);
        void loadChanges();
      })
      .catch((err) => setError(err instanceof Error ? err.message : 'Could not load approval rules'));
  }, []);

  const has = (type: ApprovalType) => rules?.some((r) => r.request_type === type && r.active) ?? false;
  // Purchases always need a chain; a disposal chain only when disposal approval is switched on.
  const needed: ApprovalType[] = ['PROCUREMENT', ...(settings?.require_disposal_approval ? (['DISPOSAL'] as const) : [])];
  const missing = rules ? needed.filter((t) => !has(t)) : [];
  const addable = rules ? TYPES.filter((t) => !has(t)) : [];
  const incomplete = rules?.some((r) => r.steps.some((s) => s.approver_user_ids.length === 0)) ?? false;

  function update(index: number, patch: Partial<ApprovalRuleRow>) {
    setRules((list) => list && list.map((r, i) => (i === index ? { ...r, ...patch } : r)));
  }

  function updateStep(ruleIndex: number, stepIndex: number, patch: Partial<ApprovalRuleStep>) {
    setRules((list) =>
      list &&
      list.map((r, i) =>
        i === ruleIndex ? { ...r, steps: r.steps.map((s, j) => (j === stepIndex ? { ...s, ...patch } : s)) } : r,
      ),
    );
  }

  function moveStep(ruleIndex: number, stepIndex: number, delta: number) {
    setRules((list) =>
      list &&
      list.map((r, i) => {
        if (i !== ruleIndex) return r;
        const steps = [...r.steps];
        const target = stepIndex + delta;
        if (target < 0 || target >= steps.length) return r;
        [steps[stepIndex], steps[target]] = [steps[target], steps[stepIndex]];
        return { ...r, steps };
      }),
    );
  }

  function addChain(type: ApprovalType) {
    setRules((list) => [
      ...(list ?? []),
      {
        id: null,
        request_type: type,
        name: TYPE_LABELS[type],
        steps: type === 'OTHER' ? [newStep('Approval')] : purchaseSteps(),
        active: true,
      },
    ]);
  }

  async function saveRules() {
    if (!rules) return;
    setBusy(true);
    setError('');
    try {
      const body = rules.map((r) => ({
        request_type: r.request_type,
        name: r.name.trim() || TYPE_LABELS[r.request_type],
        active: r.active,
        steps: r.steps.map((s, i) => ({
          label: s.label.trim() || `Stage ${i + 1}`,
          approver_user_ids: s.approver_user_ids,
          time_limit_days: s.time_limit_days,
        })),
      }));
      setRules(await api<ApprovalRuleRow[]>('/api/approvals/rules', { method: 'PUT', body: JSON.stringify(body) }));
      notify('Approval rules saved.');
      void loadChanges();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not save the rules');
    } finally {
      setBusy(false);
    }
  }

  async function saveSettings() {
    if (!settings) return;
    setBusy(true);
    setError('');
    try {
      setSettings(await api<ApprovalSettings>('/api/settings/approvals', { method: 'PUT', body: JSON.stringify(settings) }));
      notify('Options saved.');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not save the options');
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="panel">
      <h2>Approval rules</h2>
      <p className="muted">Name who approves each stage. Everyone named can act at once, and the first to respond decides it.</p>
      {error ? <div className="alert error">{error}</div> : null}

      {!rules ? (
        <p className="muted">Loading…</p>
      ) : (
        <>
          {missing.length > 0 ? (
            <div className="alert warning" role="alert">
              <strong>No approval chain is set up for: {missing.map((t) => TYPE_LABELS[t]).join(', ')}.</strong> These requests cannot
              be sent until you add the chain below (button), tick the approvers under each stage, and save.
            </div>
          ) : null}
          {rules.map((rule, ri) => (
            <div key={ri} className="rule-card">
              <div className="rule-head">
                <strong>{TYPE_LABELS[rule.request_type]}</strong>
                <button type="button" className="btn compact" onClick={() => setRules(rules.filter((_, i) => i !== ri))}>
                  Remove chain
                </button>
              </div>
              <ol className="rule-steps">
                {rule.steps.map((step, si) => (
                  <li key={si}>
                    <input
                      aria-label={`Stage ${si + 1} name`}
                      placeholder="Stage name, e.g. Operations approval"
                      value={step.label}
                      onChange={(e) => updateStep(ri, si, { label: e.target.value })}
                    />
                    <PeoplePicker
                      stepName={step.label || `stage ${si + 1}`}
                      people={people}
                      value={step.approver_user_ids}
                      onChange={(ids) => updateStep(ri, si, { approver_user_ids: ids })}
                    />
                    <label>
                      Late after (working days)
                      <input
                        type="number"
                        min={1}
                        max={30}
                        value={step.time_limit_days}
                        onChange={(e) => updateStep(ri, si, { time_limit_days: Number(e.target.value) })}
                      />
                    </label>
                    <span className="step-buttons">
                      <button type="button" className="btn compact" aria-label="Move stage up" onClick={() => moveStep(ri, si, -1)}>
                        ↑
                      </button>
                      <button type="button" className="btn compact" aria-label="Move stage down" onClick={() => moveStep(ri, si, 1)}>
                        ↓
                      </button>
                      <button
                        type="button"
                        className="btn compact"
                        disabled={rule.steps.length === 1}
                        onClick={() => update(ri, { steps: rule.steps.filter((_, j) => j !== si) })}
                      >
                        Remove
                      </button>
                    </span>
                  </li>
                ))}
              </ol>
              <button type="button" className="btn compact" onClick={() => update(ri, { steps: [...rule.steps, newStep()] })}>
                Add stage
              </button>
            </div>
          ))}
          <div className="form-actions">
            {addable.map((t) => (
              <button key={t} type="button" className="btn compact" onClick={() => addChain(t)}>
                Add {TYPE_LABELS[t]} chain
              </button>
            ))}
            <button type="button" className="btn primary" disabled={busy || incomplete || rules.length === 0} onClick={() => void saveRules()}>
              {busy ? 'Saving…' : 'Save approval rules'}
            </button>
            {incomplete ? <span className="muted">Every stage needs at least one approver.</span> : null}
            {rules.length === 0 ? <span className="muted">Add a chain first.</span> : null}
          </div>
        </>
      )}

      {settings ? (
        <section className="settings-block" aria-label="Options">
          <h3>Options</h3>
          <div className="option-list">
            <label className="checkbox">
            <input
              type="checkbox"
              checked={settings.require_quotation}
              onChange={(e) => setSettings({ ...settings, require_quotation: e.target.checked })}
            />
            Purchases need a recommended vendor quotation before approval
          </label>
          <label className="checkbox">
            <input
              type="checkbox"
              checked={settings.reminders_enabled}
              onChange={(e) => setSettings({ ...settings, reminders_enabled: e.target.checked })}
            />
            Tell the requester when a stage is late
          </label>
          <label className="checkbox">
            <input
              type="checkbox"
              checked={settings.require_disposal_approval}
              onChange={(e) => setSettings({ ...settings, require_disposal_approval: e.target.checked })}
            />
            Disposing of an asset needs an approved request
          </label>
          </div>
          <div className="form-actions">
            <button type="button" className="btn" disabled={busy} onClick={() => void saveSettings()}>
              Save options
            </button>
          </div>
        </section>
      ) : null}

      {changes.length > 0 ? (
        <details className="settings-block">
          <summary>Recent changes ({Math.min(changes.length, 10)})</summary>
          <div className="table-scroll">
            <table className="audit-table">
              <thead>
                <tr>
                  <th>When</th>
                  <th>Who</th>
                  <th>Change</th>
                </tr>
              </thead>
              <tbody>
                {changes.slice(0, 10).map((c) => (
                  <tr key={c.id}>
                    <td className="nowrap">{formatIstDateTime(c.created_at)}</td>
                    <td>{c.actor_name ?? '—'}</td>
                    <td>{c.summary ?? c.action}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
      ) : null}
    </section>
  );
}
