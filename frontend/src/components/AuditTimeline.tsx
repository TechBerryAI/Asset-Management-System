import { formatIstDateTime } from '../format';
import type { AuditChange, AuditRecord } from '../types';
import { auditValue, sourceLabel } from '../auditFormat';

const ENTITY_LABELS: Record<string, string> = {
  asset: 'Asset',
  specification: 'Specification',
  assignment: 'Assignment',
  assignment_member: 'Team member',
  return: 'Return',
  repair: 'Repair',
  attachment: 'Attachment',
  inspection: 'Inspection',
  vendor: 'Vendor',
  employee: 'Employee',
  software: 'Software/Application',
  subscription: 'Subscription',
  allocation: 'Allocation',
};

function fieldLabel(change: AuditChange) {
  const entity = ENTITY_LABELS[change.entity] ?? change.entity.replaceAll('_', ' ');
  const field = change.field.replaceAll('_', ' ');
  return `${entity} · ${field}`;
}

export function ChangeList({ changes, limit = 40 }: { changes: AuditChange[]; limit?: number }) {
  if (!changes.length) return null;
  const shown = changes.slice(0, limit);
  return (
    <table className="audit-changes">
      <thead>
        <tr>
          <th>Field</th>
          <th>Old</th>
          <th aria-hidden="true" />
          <th>New</th>
        </tr>
      </thead>
      <tbody>
        {shown.map((c, i) => (
          <tr key={`${c.entity}-${c.id ?? ''}-${c.field}-${i}`}>
            <td>{fieldLabel(c)}</td>
            <td className="audit-old">{auditValue(c.old)}</td>
            <td aria-hidden="true">→</td>
            <td className="audit-new">{auditValue(c.new)}</td>
          </tr>
        ))}
        {changes.length > shown.length ? (
          <tr>
            <td colSpan={4} className="muted">
              {changes.length - shown.length} more field(s). Export the audit log to see all of them.
            </td>
          </tr>
        ) : null}
      </tbody>
    </table>
  );
}

export default function AuditTimeline({ records }: { records: AuditRecord[] }) {
  if (!records.length) return <p className="muted">No audit records yet.</p>;
  return (
    <ol className="timeline audit-timeline">
      {records.map((r) => (
        <li key={r.id}>
          <div className="timeline-body">
            <div className="timeline-meta">
              <strong>{r.action.replaceAll('_', ' ')}</strong>
              <span className="timeline-date">{formatIstDateTime(r.created_at)}</span>
            </div>
            {r.summary ? <p>{r.summary}</p> : null}
            {r.reason ? (
              <p className="audit-reason">
                <strong>Reason:</strong> {r.reason}
              </p>
            ) : null}
            <ChangeList changes={r.changes} limit={12} />
            <small className="muted">
              by {r.actor_name || 'System'}
              {r.actor_email ? ` (${r.actor_email})` : ''} · {sourceLabel(r.source)}
              {r.reference_no ? ` · ${r.reference_no}` : ''}
            </small>
          </div>
        </li>
      ))}
    </ol>
  );
}
