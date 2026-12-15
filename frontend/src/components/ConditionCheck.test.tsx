import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useState } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { api } from '../api/client';
import {
  ConditionCheckField,
  OVERRIDE_REASON_MISSING,
  conditionPayload,
  photoOverrideReason,
  saveCondition,
  type ConditionDraft,
  type Shot,
} from './ConditionCheck';

const auth = vi.hoisted(() => ({ canHandlePhotoEvidence: true }));
vi.mock('../auth/AuthContext', () => ({ useAuth: () => ({ canHandlePhotoEvidence: auth.canHandlePhotoEvidence }) }));
vi.mock('../api/client', () => ({ api: vi.fn() }));
const mockedApi = vi.mocked(api);

function templateWith(required: boolean, minPhotos = 2) {
  return {
    asset_id: 6,
    asset_code: 'LFT-1',
    kind: 'computer',
    rule: { stage: 'RETURN', label: 'Return by employee', required, min_photos: minPhotos, applies: true },
    checklist: [],
    check_values: [],
    overall_conditions: ['Good', 'Damaged', 'Beyond repair'],
    photo_slots: ['Front', 'Back'],
    previous_inspection_id: null,
  };
}

const target = { assetId: 6, stage: 'RETURN' };
const required = { required: true, min_photos: 2, label: 'Return by employee' };

function shot(id: number): Shot {
  return { id, file: new File(['x'], `p${id}.png`, { type: 'image/png' }), url: 'blob:x', label: 'Front' };
}

/** Renders the field and keeps the form's draft where the test can read it, as the real form does. */
function setup() {
  const latest: { draft: ConditionDraft | null } = { draft: null };
  function Harness() {
    const [draft, setDraft] = useState<ConditionDraft | null>(null);
    latest.draft = draft;
    return <ConditionCheckField assetId={6} stage="RETURN" value={draft} onChange={setDraft} />;
  }
  render(<Harness />);
  return latest;
}

beforeEach(() => {
  auth.canHandlePhotoEvidence = true;
  mockedApi.mockReset();
  mockedApi.mockResolvedValue(templateWith(true));
  URL.createObjectURL = vi.fn(() => 'blob:x');
  URL.revokeObjectURL = vi.fn();
});

describe('ConditionCheckField', () => {
  it('is one inline upload section: no checklist, no camera button, no Minor wear', async () => {
    const user = userEvent.setup({ applyAccept: false });
    setup();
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

  it('shows nothing, and asks the server for nothing, to anyone who is not an IT Admin', () => {
    auth.canHandlePhotoEvidence = false;
    const { container } = render(<ConditionCheckField assetId={6} stage="RETURN" value={null} onChange={() => undefined} />);
    expect(container).toBeEmptyDOMElement();
    expect(screen.queryByText(/Photo proof/)).not.toBeInTheDocument();
    expect(mockedApi).not.toHaveBeenCalled();
  });

  it('offers the override only where photos are required, and asks for a reason', async () => {
    const user = userEvent.setup();
    const form = setup();
    const toggle = await screen.findByRole('checkbox', { name: /cannot provide the photos/i });
    expect(screen.getByLabelText('Choose photos')).toBeInTheDocument();

    await user.click(toggle);
    // Photos and the override do not go together.
    expect(screen.queryByLabelText('Choose photos')).not.toBeInTheDocument();
    const reason = screen.getByRole('textbox', { name: /reason the photos cannot be provided/i });
    expect(screen.getByText(OVERRIDE_REASON_MISSING)).toBeInTheDocument();
    expect(screen.getByRole('status')).toHaveTextContent(/recorded as an override, not as photos/i);
    expect(screen.getByRole('status')).toHaveTextContent(/your name, the date and time, the asset, this step and your reason/i);

    await user.type(reason, '  Camera is broken  ');
    expect(screen.queryByText(OVERRIDE_REASON_MISSING)).not.toBeInTheDocument();
    expect(photoOverrideReason(form.draft)).toBe('Camera is broken');

    // Ticking it off brings the upload back and drops the override.
    await user.click(screen.getByRole('checkbox', { name: /cannot provide the photos/i }));
    expect(screen.getByLabelText('Choose photos')).toBeInTheDocument();
    expect(photoOverrideReason(form.draft)).toBeNull();
  });

  it('removes photos already added when the override is chosen', async () => {
    const user = userEvent.setup({ applyAccept: false });
    const form = setup();
    await user.upload(await screen.findByLabelText('Choose photos'), [new File(['a'], 'front.png', { type: 'image/png' })]);
    expect(form.draft?.shots).toHaveLength(1);
    await user.click(screen.getByRole('checkbox', { name: /cannot provide the photos/i }));
    expect(form.draft?.shots).toHaveLength(0);
    expect(screen.queryByLabelText('Label for front.png')).not.toBeInTheDocument();
  });

  it('has no override where photos are optional', async () => {
    mockedApi.mockResolvedValue(templateWith(false, 0));
    setup();
    expect(await screen.findByText(/Photos are optional here/)).toBeInTheDocument();
    expect(screen.queryByRole('checkbox', { name: /cannot provide the photos/i })).not.toBeInTheDocument();
  });

  it('tells the form what the rule needs, so a save can be refused before anything is sent', async () => {
    const form = setup();
    await screen.findByText(/upload at least 2 photo/i);
    expect(form.draft?.rule).toEqual({ required: true, min_photos: 2, label: 'Return by employee' });
  });
});

describe('saveCondition and conditionPayload', () => {
  it('sends nothing when no photos were added and none are required', async () => {
    expect(await saveCondition(null, target)).toBeNull();
    expect(await saveCondition({ shots: [], overall: 'Good', rule: { ...required, required: false } }, target)).toBeNull();
    expect(mockedApi).not.toHaveBeenCalled();
  });

  it('refuses too few photos where they are required, before anything is uploaded', async () => {
    await expect(saveCondition({ shots: [], overall: 'Good', rule: required }, target)).rejects.toThrow(
      /Return by employee needs at least 2 photo\(s\); 0 added/,
    );
    await expect(saveCondition({ shots: [shot(1)], overall: 'Good', rule: required }, target)).rejects.toThrow(/1 added/);
    await expect(saveCondition({ shots: [shot(1)], overall: 'Good', rule: required }, target)).rejects.toThrow(/override/);
    expect(mockedApi).not.toHaveBeenCalled();
  });

  it('uploads enough photos as one check and returns it', async () => {
    mockedApi.mockResolvedValue({ id: 31 });
    const saved = await saveCondition({ shots: [shot(1), shot(2)], overall: 'Good', rule: required }, target);
    expect(saved).toEqual({ id: 31 });
    expect(mockedApi).toHaveBeenCalledWith('/api/inspections', expect.objectContaining({ method: 'POST' }));
  });

  it.each(['', '   ', '\n  '])('refuses an override with a blank reason (%j)', async (blank) => {
    const draft: ConditionDraft = { shots: [], overall: 'Good', rule: required, override: blank };
    await expect(saveCondition(draft, target)).rejects.toThrow(OVERRIDE_REASON_MISSING);
    await expect(conditionPayload(draft, target)).rejects.toThrow(OVERRIDE_REASON_MISSING);
    expect(mockedApi).not.toHaveBeenCalled();
  });

  it('sends the trimmed reason and uploads nothing when the requirement is overridden', async () => {
    const draft: ConditionDraft = { shots: [], overall: 'Good', rule: required, override: '  Camera broken  ' };
    expect(await conditionPayload(draft, target)).toEqual({ inspection_id: null, photo_override_reason: 'Camera broken' });
    expect(mockedApi).not.toHaveBeenCalled();
  });

  it('sends the check and no override when photos are provided', async () => {
    mockedApi.mockResolvedValue({ id: 8 });
    const draft: ConditionDraft = { shots: [shot(1), shot(2)], overall: 'Good', rule: required };
    expect(await conditionPayload(draft, target)).toEqual({ inspection_id: 8, photo_override_reason: null });
  });
});
