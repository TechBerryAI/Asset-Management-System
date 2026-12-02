import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useState } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { api } from '../api/client';
import { ConditionCheckField, saveCondition, type ConditionDraft } from './ConditionCheck';

vi.mock('../api/client', () => ({ api: vi.fn() }));
const mockedApi = vi.mocked(api);

const template = {
  asset_id: 6,
  asset_code: 'LFT-1',
  kind: 'computer',
  rule: { stage: 'RETURN', label: 'Return', required: true, min_photos: 2, applies: true },
  checklist: [],
  check_values: [],
  overall_conditions: ['Good', 'Damaged', 'Beyond repair'],
  photo_slots: ['Front', 'Back'],
  previous_inspection_id: null,
};

function Harness() {
  const [draft, setDraft] = useState<ConditionDraft | null>(null);
  return <ConditionCheckField assetId={6} stage="RETURN" value={draft} onChange={setDraft} />;
}

describe('ConditionCheckField', () => {
  beforeEach(() => {
    mockedApi.mockReset();
    mockedApi.mockResolvedValue(template);
    URL.createObjectURL = vi.fn(() => 'blob:x');
    URL.revokeObjectURL = vi.fn();
  });

  it('is one inline upload section: no checklist, no camera button, no Minor wear', async () => {
    const user = userEvent.setup({ applyAccept: false });
    render(<Harness />);
    expect(await screen.findByText(/upload at least 2 photo/i)).toBeInTheDocument();
    expect(screen.queryByText('Checklist')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /take photo/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /take condition check/i })).not.toBeInTheDocument();

    const input = screen.getByLabelText('Choose photos') as HTMLInputElement;
    expect(input.accept).toContain('image/*');
    await user.upload(input, [
      new File(['a'], 'front.png', { type: 'image/png' }),
      new File(['b'], 'back.heic', { type: '' }),
      new File(['c'], 'notes.txt', { type: 'text/plain' }),
    ]);
    expect(screen.getByText(/1 file\(s\) skipped/)).toBeInTheDocument();
    expect(screen.getByLabelText('Label for front.png')).toHaveValue('Front');
    expect(screen.getByLabelText('Label for back.heic')).toHaveValue('Back');
    const options = Array.from(screen.getByLabelText('Overall condition').querySelectorAll('option')).map((o) => o.textContent);
    expect(options).toEqual(['Good', 'Damaged', 'Beyond repair']);
  });
});

describe('saveCondition', () => {
  it('sends nothing when no photos were added', async () => {
    expect(await saveCondition(null, { assetId: 6, stage: 'RETURN' })).toBeNull();
  });
});
