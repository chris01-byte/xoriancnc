import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import type { AccessMethod, AccessResponse } from '../src/api/protocol';
import { AccessDialog } from '../src/components/access-dialog';
import { de } from '../src/i18n/de';

afterEach(cleanup);

const accepted: AccessResponse = {
  v: 1,
  type: 'access.response',
  id: 'a',
  status: 'accepted',
  role: 'operator',
  access_token: 'a'.repeat(43),
};
const refused = (reason: string, locked_seconds?: number): AccessResponse => ({
  v: 1,
  type: 'access.response',
  id: 'a',
  status: 'rejected',
  reason,
  locked_seconds,
});

interface Setting {
  isStopWaiting?: boolean;
  method?: AccessMethod;
  onAuthenticate?: (secret: string) => Promise<AccessResponse>;
  refusal?: AccessResponse | null;
  wasLoggedIn?: boolean;
}

const dialog = ({
  method = 'access_key',
  onAuthenticate = vi.fn(),
  refusal = null,
  wasLoggedIn = false,
  ...rest
}: Setting = {}) => (
  <AccessDialog
    {...rest}
    login={{ method, refusal }}
    onAuthenticate={onAuthenticate}
    wasLoggedIn={wasLoggedIn}
  />
);
const field = (method: AccessMethod = 'access_key') =>
  screen.getByLabelText<HTMLInputElement>(de.access[method].secret);
const submit = () => screen.getByRole('button', { name: de.access.submit });

describe('AccessDialog', () => {
  it('gibt nur weiter, was jemand eingetippt oder eingefügt hat', async () => {
    const authenticate = vi.fn().mockResolvedValue(accepted);
    render(dialog({ onAuthenticate: authenticate }));
    expect(submit()).toBeDisabled();

    // Beim Kopieren aus dem Terminal kommt leicht ein Leerzeichen mit.
    fireEvent.change(field(), { target: { value: ' geheim ' } });
    fireEvent.click(submit());

    await waitFor(() => expect(authenticate).toHaveBeenCalledWith('geheim'));
    await waitFor(() => expect(field()).toHaveValue(''));
  });

  it('nimmt der Seite darunter den Fokus und meldet auch mit der Eingabetaste an', () => {
    // Sonst traf Enter nach dem Tippen noch einen Knopf der Seite.
    const authenticate = vi.fn().mockReturnValue(new Promise(() => undefined));
    render(dialog({ onAuthenticate: authenticate }));
    const form = screen.getByRole('dialog');
    expect(form).toHaveFocus();

    fireEvent.submit(form);
    expect(authenticate).not.toHaveBeenCalled();
    fireEvent.change(field(), { target: { value: 'geheim' } });
    fireEvent.submit(form);
    // Zweimal Enter meldet nicht zweimal an.
    fireEvent.submit(form);
    expect(authenticate).toHaveBeenCalledTimes(1);
  });

  it('sagt am Rechner, wo der Schlüssel steht, und im Netz, was dort nicht geht', () => {
    // Wörtlich und nicht aus der Sprachdatei: Vertauscht jemand sie dort, fällt es sonst nicht auf.
    const rendered = render(dialog());
    expect(screen.getByRole('dialog')).toHaveTextContent('Zugangsschlüssel dieses Rechners');
    expect(screen.getByRole('dialog')).toHaveTextContent('im Terminal');

    rendered.rerender(dialog({ method: 'password' }));
    expect(screen.getByRole('dialog')).toHaveTextContent('Bedienen und anhalten geht nur');
    expect(field('password')).toBeInTheDocument();
  });

  it('nennt, warum die letzte Anmeldung scheiterte, auch die von selbst versuchte', () => {
    const rendered = render(dialog({ refusal: refused('invalid_secret') }));
    expect(screen.getByRole('alert')).toHaveTextContent(de.access.access_key.refused);

    rendered.rerender(dialog({ method: 'password', refusal: refused('invalid_secret') }));
    expect(screen.getByRole('alert')).toHaveTextContent(de.access.password.refused);

    rendered.rerender(dialog({ method: 'password', refusal: refused('locked', 960) }));
    expect(screen.getByRole('alert')).toHaveTextContent('etwa 16 min lang keine Anmeldung');
  });

  it('sagt es, wenn auf die Anmeldung keine Antwort kommt', async () => {
    render(dialog({ onAuthenticate: vi.fn().mockRejectedValue(new Error('weg')) }));
    fireEvent.change(field(), { target: { value: 'geheim' } });
    fireEvent.click(submit());

    expect(await screen.findByRole('alert')).toHaveTextContent(de.access.failed);
    // Was getippt ist, bleibt stehen.
    expect(field()).toHaveValue('geheim');
    expect(submit()).toBeEnabled();
  });

  it('SAFETY: lässt den Browser am Rechner kein Passwort speichern', () => {
    // Seine Blase lag auf „Stopp“ und schluckte den ersten Druck. Im Netz gibt es kein „Stopp“.
    const rendered = render(dialog());
    expect(field()).toHaveAttribute('type', 'text');
    expect(field()).toHaveAttribute('autocomplete', 'off');
    expect(field()).toHaveClass('login__secret');

    rendered.rerender(dialog({ method: 'password' }));
    expect(field('password')).toHaveAttribute('type', 'password');
  });

  it('SAFETY: nennt nach einer Unterbrechung den Not-Aus und einen wartenden Stopp', () => {
    // Vielleicht läuft gerade ein Programm. Einen Stopp gibt es hier nicht.
    const rendered = render(dialog({ isStopWaiting: true, wasLoggedIn: true }));
    expect(screen.getByRole('alert')).toHaveTextContent('Not-Aus');
    expect(screen.getByText(de.access.stopWaiting)).toBeInTheDocument();

    rendered.rerender(dialog());
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(screen.queryByText(de.access.stopWaiting)).not.toBeInTheDocument();
  });
});
