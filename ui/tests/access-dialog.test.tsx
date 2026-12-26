import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { useState, type ReactNode } from 'react';
import { afterEach, describe, expect, it, onTestFinished, vi } from 'vitest';

import type { AccessMethod, AccessResponse } from '../src/api/protocol';
import { AccessDialog } from '../src/components/access-dialog';
import { de } from '../src/i18n/de';
import type { LoginState } from '../src/state/machine-store';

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
  login?: Partial<LoginState>;
  notice?: ReactNode;
  onAuthenticate?: (secret: string) => Promise<AccessResponse>;
  typed?: string;
  wasLoggedIn?: boolean;
}

const start: LoginState = {
  method: 'access_key',
  refusal: null,
  lockedUntil: null,
  retries: false,
};

/** Der Dialog und ein Rahmen, der sich merkt, was jemand tippt. */
function Login({ login, typed = '', ...rest }: Setting) {
  const [text, setText] = useState(typed);
  return (
    <AccessDialog
      onAuthenticate={vi.fn()}
      wasLoggedIn={false}
      {...rest}
      login={{ ...start, ...login }}
      onType={setText}
      typed={text}
    />
  );
}
const dialog = (setting: Setting = {}) => <Login {...setting} />;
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

    rendered.rerender(dialog({ login: { method: 'password' } }));
    expect(screen.getByRole('dialog')).toHaveTextContent('Bedienen und anhalten geht nur');
    expect(field('password')).toBeInTheDocument();
  });

  it('findet den Schlüssel auch, wenn jemand beide Zeilen aus dem Terminal einfügt', () => {
    // Das Feld verschluckt den Zeilenumbruch, und an den Schlüssel hängte sich „Es gilt das Profil“.
    const lines =
      'Oberfläche öffnen: http://127.0.0.1:8400/#key=Ab-9_z\nEs gilt das Profil „sim“.\n';
    const clipboardData = { getData: () => lines };
    const rendered = render(dialog());
    expect(fireEvent.paste(field(), { clipboardData })).toBe(false);
    expect(field()).toHaveValue('Ab-9_z');

    // Alles andere fügt der Browser selbst ein, und ein Kennwort ist, was es ist.
    expect(fireEvent.paste(field(), { clipboardData: { getData: () => 'Ab-9_z' } })).toBe(true);
    rendered.rerender(dialog({ login: { method: 'password' } }));
    expect(fireEvent.paste(field('password'), { clipboardData })).toBe(true);
  });

  it('nennt, warum die letzte Anmeldung scheiterte, auch die von selbst versuchte', () => {
    const refusal = refused('invalid_secret');
    const rendered = render(dialog({ login: { refusal } }));
    expect(screen.getByRole('alert')).toHaveTextContent('Dieser Schlüssel gilt nicht.');

    rendered.rerender(dialog({ login: { method: 'password', refusal } }));
    expect(screen.getByRole('alert')).toHaveTextContent('Das Kennwort stimmt nicht.');
  });

  it('zählt eine Sperre herunter und nimmt danach sofort wieder ein Kennwort an', async () => {
    vi.useFakeTimers();
    onTestFinished(() => void vi.useRealTimers());
    const authenticate = vi.fn().mockResolvedValue(accepted);
    const login = {
      method: 'password',
      refusal: refused('locked', 960),
      lockedUntil: performance.now() + 960_000,
      retries: true,
    } as const;
    const show = () => dialog({ login, onAuthenticate: authenticate, typed: 'Kennwort' });
    const rendered = render(show());
    expect(screen.getByRole('alert')).toHaveTextContent('noch etwa 16 min lang keine Anmeldung');
    // Ein Tablet an der Wand hat niemanden, der darauf wartet.
    expect(screen.getByText(de.access.retries)).toBeInTheDocument();
    expect(submit()).toBeDisabled();
    fireEvent.submit(screen.getByRole('dialog'));
    expect(authenticate).not.toHaveBeenCalled();

    await act(() => vi.advanceTimersByTimeAsync(930_000));
    expect(screen.getByRole('alert')).toHaveTextContent('noch etwa 30 s lang keine Anmeldung');
    await act(() => vi.advanceTimersByTimeAsync(31_000));
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(screen.queryByText(de.access.retries)).not.toBeInTheDocument();
    fireEvent.click(submit());
    expect(authenticate).toHaveBeenCalledWith('Kennwort');

    rendered.rerender(dialog({ login: { ...login, lockedUntil: performance.now() + 60_000 } }));
  });

  it('sagt auch, dass das Kennwort falsch war, wenn genau dieser Versuch sperrt', () => {
    const lockedUntil = performance.now() + 60_000;
    const refusal = refused('invalid_secret', 60);
    render(dialog({ login: { method: 'password', refusal, lockedUntil } }));
    const texts = screen.getAllByRole('alert').map(({ textContent }) => textContent);
    expect(texts).toEqual([
      'Das Kennwort stimmt nicht.',
      expect.stringContaining('noch etwa 60 s lang keine Anmeldung'),
    ]);
    // Dieses Gerät kennt kein anderes. Dann verspricht es auch nichts.
    expect(screen.queryByText(de.access.retries)).not.toBeInTheDocument();
  });

  it('nimmt am Rechner auch die ganze Adresse aus dem Terminal', async () => {
    const authenticate = vi.fn().mockResolvedValue(accepted);
    const typed = ' http://127.0.0.1:8400/#key=Ab-9_z\n';
    const rendered = render(dialog({ onAuthenticate: authenticate, typed }));
    fireEvent.click(submit());
    await waitFor(() => expect(authenticate).toHaveBeenLastCalledWith('Ab-9_z'));
    rendered.unmount();

    // Ein Kennwort darf so aussehen.
    const login = { method: 'password' } as const;
    render(dialog({ login, onAuthenticate: authenticate, typed: 'a#key=b' }));
    fireEvent.click(submit());
    await waitFor(() => expect(authenticate).toHaveBeenLastCalledWith('a#key=b'));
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

    rendered.rerender(dialog({ login: { method: 'password' } }));
    expect(field('password')).toHaveAttribute('type', 'password');
  });

  it('SAFETY: nennt nach einer Unterbrechung den Not-Aus, mit und ohne wartenden Stopp', () => {
    // Vielleicht läuft gerade ein Programm. Einen Stopp gibt es hier nicht.
    const rendered = render(dialog({ wasLoggedIn: true }));
    expect(screen.getByRole('alert')).toHaveTextContent('Not-Aus');

    // Der Hinweis auf den Stopp sagt es schon, und kleine Bildschirme sind niedrig.
    rendered.rerender(dialog({ notice: <p role="alert">Stopp fehlt</p>, wasLoggedIn: true }));
    expect(screen.getByRole('alert')).toHaveTextContent('Stopp fehlt');
    expect(screen.getByRole('dialog')).toContainElement(screen.getByRole('alert'));

    rendered.rerender(dialog());
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });
});
