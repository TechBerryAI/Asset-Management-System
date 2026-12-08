import { describe, expect, it } from 'vitest';
import { sensitiveEdits } from './assetEdits';

const existing = {
  purchase_cost: '65000.00',
  purchase_date: '2025-01-10',
  warranty_months: 12,
  condition: 'Refurbished',
};

const same = { purchase_cost: '65000', purchase_date: '2025-01-10', warranty_months: 12, condition: 'Refurbished' };

describe('sensitiveEdits', () => {
  it('finds nothing when the sensitive fields are unchanged', () => {
    expect(sensitiveEdits(existing, same)).toEqual([]);
  });

  it('flags cost, purchase date, warranty and a worse condition', () => {
    expect(
      sensitiveEdits(existing, {
        purchase_cost: '60000',
        purchase_date: '2025-02-01',
        warranty_months: 24,
        condition: 'Damaged',
      }),
    ).toEqual(['purchase cost', 'purchase date', 'warranty', 'condition made worse']);
  });

  it('does not flag a better condition or filling an empty value', () => {
    expect(sensitiveEdits(existing, { ...same, condition: 'New' })).toEqual([]);
    expect(
      sensitiveEdits(
        { purchase_cost: null, purchase_date: null, warranty_months: null, condition: 'New' },
        { purchase_cost: '1000', purchase_date: '2025-01-01', warranty_months: 12, condition: 'New' },
      ),
    ).toEqual([]);
  });
});
