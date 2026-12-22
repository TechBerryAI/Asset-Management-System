import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import { NoticeProvider, useNotice } from './NoticeContext';

function Trigger({ message, title }: { message: string; title?: string }) {
  const { notify } = useNotice();
  return (
    <button type="button" onClick={() => notify(message, title)}>
      Do it
    </button>
  );
}

describe('NoticeProvider', () => {
  it('shows a success popup with the action title and message', async () => {
    const user = userEvent.setup();
    render(
      <NoticeProvider>
        <Trigger message="AST-1 is now available." title="Asset returned" />
      </NoticeProvider>,
    );
    await user.click(screen.getByRole('button', { name: 'Do it' }));
    const dialog = screen.getByRole('dialog', { name: 'Asset returned' });
    expect(dialog).toHaveTextContent('AST-1 is now available.');
  });

  it('can be dismissed with Done', async () => {
    const user = userEvent.setup();
    render(
      <NoticeProvider>
        <Trigger message="Vendor Acme added." title="Vendor registered" />
      </NoticeProvider>,
    );
    await user.click(screen.getByRole('button', { name: 'Do it' }));
    await user.click(screen.getByRole('button', { name: 'Done' }));
    expect(screen.queryByText('Vendor Acme added.')).not.toBeInTheDocument();
  });

  it('does nothing without a provider, so pages work in isolation', async () => {
    const user = userEvent.setup();
    render(<Trigger message="ignored" />);
    await user.click(screen.getByRole('button', { name: 'Do it' }));
    expect(screen.queryByText('ignored')).not.toBeInTheDocument();
  });
});
