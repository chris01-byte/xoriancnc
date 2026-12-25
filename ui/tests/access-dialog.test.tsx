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

    // SAFETY: Wörtlich und nicht aus der Sprachdatei: Vertauscht jemand sie dort, fällt es sonst nicht auf.
    fireEvent.click(dialog.getByLabelText('Bedienen'));
    fireEvent.change(dialog.getByLabelText(de.access.pin), { target: { value: '1234' } });
    fireEvent.click(dialog.getByRole('button', { name: de.access.submit }));

    await waitFor(() => expect(authenticate).toHaveBeenCalledWith('operator', '1234'));
    expect(dialog.getByLabelText(de.access.pin)).toHaveValue('');
  });

  it('nimmt der Seite darunter den Fokus und meldet auch mit der Eingabetaste an', () => {
    // Sonst traf Enter nach dem Tippen der PIN noch einen Knopf der Seite.
    const authenticate = vi.fn().mockReturnValue(new Promise(() => undefined));
    render(<AccessDialog lastRole={null} onAuthenticate={authenticate} />);
    const dialog = screen.getByRole('dialog');
    expect(dialog).toHaveFocus();

    fireEvent.submit(dialog);
    expect(authenticate).not.toHaveBeenCalled();
    fireEvent.change(screen.getByLabelText(de.access.pin), { target: { value: '1234' } });
    fireEvent.submit(dialog);
    expect(authenticate).toHaveBeenCalledWith('observer', '1234');
    // Zweimal Enter meldet nicht zweimal an.
    fireEvent.submit(dialog);
    expect(authenticate).toHaveBeenCalledTimes(1);
  });

  it('SAFETY: lässt keine andere Rolle wählen, solange ein Stopp auf „Bedienen“ wartet', () => {
    // Wer weiter auf „Stopp“ drückte, traf hier „Beobachten“. Der Stopp wurde dann abgelehnt.
    const authenticate = vi.fn().mockReturnValue(new Promise(() => undefined));
    const dialog = (isStopWaiting: boolean) => (
      <AccessDialog
        isStopWaiting={isStopWaiting}
        lastRole="observer"
        onAuthenticate={authenticate}
      />
    );
    const rendered = render(dialog(true));
    expect(screen.queryByRole('radio')).not.toBeInTheDocument();
    expect(screen.getByText(de.access.textForStop)).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText(de.access.pin), { target: { value: '1234' } });

    // Verfällt der Stopp, während jemand tippt, springt nichts um. Nur der Grund stimmt nicht mehr.
    rendered.rerender(dialog(false));
    expect(screen.queryByRole('radio')).not.toBeInTheDocument();
    expect(screen.queryByText(de.access.textForStop)).not.toBeInTheDocument();
    expect(screen.getByText(de.access.textAsOperator)).toBeInTheDocument();
    fireEvent.submit(screen.getByRole('dialog'));
    expect(authenticate).toHaveBeenCalledWith('operator', '1234');
    rendered.unmount();

    // Wartet keiner, hat der Bediener die Wahl, bis einer dazukommt.
    const next = render(dialog(false));
    expect(screen.getByLabelText(de.access.observer)).toBeChecked();
    next.rerender(dialog(true));
    expect(screen.queryByRole('radio')).not.toBeInTheDocument();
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

  it('SAFETY: lässt den Browser kein Passwort speichern', () => {
    // Seine Blase lag auf „Stopp“ und schluckte den ersten Druck.
    render(<AccessDialog lastRole={null} onAuthenticate={vi.fn()} />);
    const pin = screen.getByLabelText(de.access.pin);
    expect(pin).toHaveAttribute('type', 'text');
    expect(pin).toHaveAttribute('autocomplete', 'off');
    expect(pin).toHaveClass('login__pin');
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
