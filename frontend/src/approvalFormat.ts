import { formatDisplayDate } from './format';
import type { ApprovalRequestRow, ApprovalType } from './types';

export const TYPE_LABELS: Record<ApprovalType, string> = {
  PROCUREMENT: 'Procurement (new asset)',
  REPLACEMENT: 'Replacement',
  DISPOSAL: 'Disposal',
  OTHER: 'Other asset request',
};

export const SHORT_TYPE: Record<ApprovalType, string> = {
  PROCUREMENT: 'Procurement',
  REPLACEMENT: 'Replacement',
  DISPOSAL: 'Disposal',
  OTHER: 'Other',
};

export function approvalAmount(value: string | null | undefined, currency = 'INR') {
  if (value == null || value === '') return '—';
  const amount = Number(value);
  if (!Number.isFinite(amount)) return '—';
  const text = new Intl.NumberFormat('en-IN', { maximumFractionDigits: 2 }).format(amount);
  return currency === 'INR' ? `₹${text}` : `${currency} ${text}`;
}

/** Who the request is waiting on, or why it stopped, in one line. */
export function requestProgress(req: ApprovalRequestRow): string | null {
  const steps = req.steps.filter((s) => s.round === req.round);
  if (req.status === 'PENDING') {
    const step = steps.find((s) => s.status === 'PENDING');
    if (!step) return null;
    const who = step.approver_names.length ? step.approver_names.join(', ') : 'an approver';
    const due = step.due_at ? ` · due ${formatDisplayDate(step.due_at)}` : '';
    return `Waiting for ${step.label}: ${who}${due}`;
  }
  if (req.status === 'REJECTED' || req.status === 'SENT_BACK') {
    const step = [...steps].reverse().find((s) => s.status === 'REJECTED' || s.status === 'SENT_BACK');
    if (!step) return null;
    const verb = req.status === 'REJECTED' ? 'Rejected' : 'Sent back';
    return `${verb} by ${step.acted_by_name ?? 'an approver'}${step.comment ? `: ${step.comment}` : ''}`;
  }
  if (req.status === 'APPROVED') return 'Approved. The action can go ahead.';
  return null;
}
