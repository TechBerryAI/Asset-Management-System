import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { api } from '../../api/client';
import type { InspectionRules } from '../../types';
import InspectionRulesPanel from './InspectionRulesPanel';

// The Admin role and the IT Admin department change the photo rules; the tests choose who is signed in.
const auth = vi.hoisted(() => ({ canManagePhotoRules: true }));
const notify = vi.hoisted(() => vi.fn());
vi.mock('../../auth/AuthContext', () => ({ useAuth: () => ({ canManagePhotoRules: auth.canManagePhotoRules }) }));
vi.mock('../../notice/NoticeContext', () => ({ useNotice: () => ({ notify }) }));
vi.mock('../../api/client', () => ({ api: vi.fn() }));
const mockedApi = vi.mocked(api);

const rules: InspectionRules = {
  applies_to: 'tracked',
  other_types_min_photos: 1,
  stages: {
    RETURN: { required: true, min_photos: 3 },
    REPAIR_DISPATCH: { required: true, min_photos: 3 },
    REPAIR_RECEIVED: { required: false, min_photos: 3 },
    ISSUE: { required: false, min_photos: 3 },
    DISPOSAL: { required: false, min_photos: 2 },
  },
};

beforeEach(() => {
  auth.canManagePhotoRules = true;
  notify.mockReset();
  mockedApi.mockReset();
  mockedApi.mockResolvedValue(rules);
});

function savedBody(): InspectionRules | null {
  const call = mockedApi.mock.calls.find(([, init]) => (init as RequestInit | undefined)?.method === 'PUT');
  const init = call?.[1] as RequestInit | undefined;
  return call ? (JSON.parse(String(init?.body)) as InspectionRules) : null;
}

describe('InspectionRulesPanel', () => {
  it('lets someone who may manage the photo rules change a rule and save it', async () => {
    const user = userEvent.setup();
    render(<InspectionRulesPanel />);

    const required = await screen.findByRole('checkbox', { name: 'Return by employee required' });
    expect(required).toBeEnabled();
    expect(screen.queryByText(/Only an Admin or an IT Admin can change these rules/)).not.toBeInTheDocument();
    await user.click(required);
    await user.click(screen.getByRole('button', { name: 'Save rules' }));

    expect(savedBody()?.stages.RETURN).toEqual({ required: false, min_photos: 3 });
    expect(notify).toHaveBeenCalledWith('Condition-check rules saved.');
  });

  it('shows anyone else the rules, but read only, with no way to save', async () => {
    auth.canManagePhotoRules = false;
    render(<InspectionRulesPanel />);

    expect(await screen.findByText(/Only an Admin or an IT Admin can change these rules/)).toBeInTheDocument();
    expect(screen.getByRole('checkbox', { name: 'Return by employee required' })).toBeChecked();
    expect(screen.getByRole('checkbox', { name: 'Return by employee required' })).toBeDisabled();
    expect(screen.getByRole('spinbutton', { name: 'Return by employee minimum photos' })).toBeDisabled();
    expect(screen.getByRole('combobox')).toBeDisabled();
    expect(screen.queryByRole('button', { name: 'Save rules' })).not.toBeInTheDocument();
    expect(savedBody()).toBeNull();
  });

  it('shows the server message if a save is refused', async () => {
    const user = userEvent.setup();
    mockedApi.mockImplementation((_path: string, init?: RequestInit) =>
      init?.method === 'PUT' ? Promise.reject(new Error('Only an Admin or an IT Admin can change the photo rules.')) : Promise.resolve(rules),
    );
    render(<InspectionRulesPanel />);

    await user.click(await screen.findByRole('button', { name: 'Save rules' }));
    expect(await screen.findByText('Only an Admin or an IT Admin can change the photo rules.')).toBeInTheDocument();
    expect(notify).not.toHaveBeenCalled();
  });
});
