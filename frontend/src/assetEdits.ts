import type { AssetDetail } from './types';

// Worst last, the same order the server uses to decide that a condition got worse.
const CONDITION_RANK: Record<string, number> = {
  New: 0,
  Refurbished: 1,
  Fair: 2,
  Damaged: 3,
  'Beyond Repair': 4,
  Obsolete: 5,
};

/** Edits the server only accepts with a reason. Filling an empty value is not one. */
export function sensitiveEdits(
  existing: Pick<AssetDetail, 'purchase_cost' | 'purchase_date' | 'warranty_months' | 'condition'>,
  next: { purchase_cost: string | null; purchase_date: string | null; warranty_months: number | null; condition: string },
): string[] {
  const found: string[] = [];
  if (existing.purchase_cost != null && Number(next.purchase_cost) !== Number(existing.purchase_cost)) {
    found.push('purchase cost');
  }
  if (existing.purchase_date && next.purchase_date !== existing.purchase_date.slice(0, 10)) {
    found.push('purchase date');
  }
  if (existing.warranty_months != null && next.warranty_months !== existing.warranty_months) {
    found.push('warranty');
  }
  const before = CONDITION_RANK[existing.condition];
  const after = CONDITION_RANK[next.condition];
  if (before !== undefined && after !== undefined && after > before) found.push('condition made worse');
  return found;
}
