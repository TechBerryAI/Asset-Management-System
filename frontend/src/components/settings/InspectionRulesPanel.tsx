import { useEffect, useState } from 'react';
import { api } from '../../api/client';
import { useAuth } from '../../auth/AuthContext';
import { useNotice } from '../../notice/NoticeContext';
import type { InspectionRules } from '../../types';

const STAGES: { key: string; label: string }[] = [
  { key: 'RETURN', label: 'Return by employee' },
  { key: 'REPAIR_DISPATCH', label: 'Sent for repair' },
  { key: 'REPAIR_RECEIVED', label: 'Received back from repair' },
  { key: 'ISSUE', label: 'Issued to employee' },
  { key: 'DISPOSAL', label: 'Disposal' },
];

/** Which steps need a condition check with photos, and how many photos (plan item 5). */
export default function InspectionRulesPanel() {
  const { notify } = useNotice();
  const { canManagePhotoRules } = useAuth();
  const [rules, setRules] = useState<InspectionRules | null>(null);
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    api<InspectionRules>('/api/settings/inspection-rules')
      .then(setRules)
      .catch((err) => setError(err instanceof Error ? err.message : 'Could not load the rules'));
  }, []);

  async function save() {
    if (!rules || !canManagePhotoRules) return;
    setSaving(true);
    setError('');
    try {
      setRules(await api<InspectionRules>('/api/settings/inspection-rules', { method: 'PUT', body: JSON.stringify(rules) }));
      notify('Condition-check rules saved.');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not save');
    } finally {
      setSaving(false);
    }
  }

  function setStage(stage: string, patch: Partial<{ required: boolean; min_photos: number }>) {
    setRules((r) => (r ? { ...r, stages: { ...r.stages, [stage]: { ...r.stages[stage], ...patch } } } : r));
  }

  return (
    <section className="panel">
      <h2>Condition checks with photos</h2>
      <p className="muted">
        A required step cannot be saved until a check with at least this many photos is taken. Values are
        examples from the plan; agree them with IT.
      </p>
      {!canManagePhotoRules ? (
        <p className="muted">Only an Admin or an IT Admin can change these rules. You can see them here.</p>
      ) : null}
      {error ? <div className="alert error">{error}</div> : null}
      {!rules ? (
        <p className="muted">Loading…</p>
      ) : (
        <>
          <div className="form-grid">
            <label>
              Applies to
              <select
                value={rules.applies_to}
                disabled={!canManagePhotoRules}
                onChange={(e) => setRules({ ...rules, applies_to: e.target.value as InspectionRules['applies_to'] })}
              >
                <option value="tracked">All tracked asset types (not consumables)</option>
                <option value="computers">Laptops and desktops only</option>
                <option value="all">Every asset</option>
              </select>
            </label>
            <label>
              Most photos asked of smaller items (mouse, monitor…)
              <input
                type="number"
                min={0}
                max={12}
                value={rules.other_types_min_photos}
                disabled={!canManagePhotoRules}
                onChange={(e) => setRules({ ...rules, other_types_min_photos: Number(e.target.value) })}
              />
            </label>
          </div>
          <table className="settings-access-table">
            <thead>
              <tr>
                <th>Step</th>
                <th>Required</th>
                <th>Minimum photos</th>
              </tr>
            </thead>
            <tbody>
              {STAGES.map((stage) => (
                <tr key={stage.key}>
                  <td>{stage.label}</td>
                  <td>
                    <input
                      type="checkbox"
                      aria-label={`${stage.label} required`}
                      checked={rules.stages[stage.key]?.required ?? false}
                      disabled={!canManagePhotoRules}
                      onChange={(e) => setStage(stage.key, { required: e.target.checked })}
                    />
                  </td>
                  <td>
                    <input
                      type="number"
                      min={0}
                      max={12}
                      aria-label={`${stage.label} minimum photos`}
                      value={rules.stages[stage.key]?.min_photos ?? 0}
                      disabled={!canManagePhotoRules}
                      onChange={(e) => setStage(stage.key, { min_photos: Number(e.target.value) })}
                    />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {canManagePhotoRules ? (
            <div className="form-actions">
              <button type="button" className="btn primary" disabled={saving} onClick={() => void save()}>
                {saving ? 'Saving…' : 'Save rules'}
              </button>
            </div>
          ) : null}
        </>
      )}
    </section>
  );
}
