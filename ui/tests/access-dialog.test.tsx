import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { AccessDialog } from '../src/components/access-dialog';
import { de } from '../src/i18n/de';

afterEach(cleanup);

describe('AccessDialog', () => {
  it('sends the chosen role and PIN only to the authentication callback', async () => {
    const authenticate = vi.fn().mockResolvedValue({
      v: 1,
      type: 'access.response',
      id: 'access-1',
      status: 'accepted',
      role: 'operator',
      access_token: 'a'.repeat(32),
    });
    const dialog = render(<AccessDialog lastRole={null} onAuthenticate={authenticate} />);

    fireEvent.click(dialog.getByLabelText(de.access.operator));
    fireEvent.change(dialog.getByLabelText(de.access.pin), { target: { value: '1234' } });
    fireEvent.click(dialog.getByRole('button', { name: de.access.submit }));

    await waitFor(() => expect(authenticate).toHaveBeenCalledWith('operator', '1234'));
    expect(dialog.getByLabelText(de.access.pin)).toHaveValue('');
  });

  it('shows a rejected PIN without changing the selected role', async () => {
    const dialog = render(
      <AccessDialog
        lastRole={null}
        onAuthenticate={vi.fn().mockResolvedValue({
          v: 1,
          type: 'access.response',
          id: 'access-2',
          status: 'rejected',
          reason: 'invalid_pin',
        })}
      />,
    );

    fireEvent.change(dialog.getByLabelText(de.access.pin), { target: { value: 'wrong' } });
    fireEvent.click(dialog.getByRole('button', { name: de.access.submit }));

    expect(await dialog.findByText(de.access.invalidPin)).toBeInTheDocument();
    expect(dialog.getByLabelText(de.access.observer)).toBeChecked();
  });

  it('SAFETY: nennt nach einer Unterbrechung den Not-Aus und die letzte Rolle', () => {
    // Vielleicht läuft gerade ein Programm. Einen Stopp gibt es hier nicht.
    const rendered = render(<AccessDialog lastRole="operator" onAuthenticate={vi.fn()} />);
    expect(screen.getByRole('alert')).toHaveTextContent('Not-Aus');
    expect(screen.getByLabelText(de.access.operator)).toBeChecked();

    rendered.unmount();
    render(<AccessDialog lastRole={null} onAuthenticate={vi.fn()} />);
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(screen.getByLabelText(de.access.observer)).toBeChecked();
  });
});
