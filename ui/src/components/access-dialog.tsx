import { useEffect, useState, type FormEvent } from 'react';

import type { AccessResponse } from '../api/protocol';
import { de } from '../i18n/de';
import { formatDuration } from '../i18n/format';
import type { LoginState } from '../state/machine-store';
import { useCover } from '../state/press-guard';
import { TouchButton } from './touch-button';

interface AccessDialogProps {
  /** Ein Stopp wartet auf die Anmeldung. */
  isStopWaiting?: boolean;
  login: LoginState;
  onAuthenticate: (secret: string) => Promise<AccessResponse>;
  /** Ob dieses Gerät schon einmal angemeldet war. */
  wasLoggedIn: boolean;
}

/**
 * Verlangt, was der Zugang braucht: am Rechner den Schlüssel, im Netz das Kennwort (ADR-0028).
 * Beides geht nur an den Service.
 */
export function AccessDialog({
  isStopWaiting = false,
  login,
  onAuthenticate,
  wasLoggedIn,
}: AccessDialogProps) {
  const [secret, setSecret] = useState('');
  const [hasFailed, setHasFailed] = useState(false);
  const [isPending, setIsPending] = useState(false);
  const surface = useCover<HTMLFormElement>();
  useEffect(() => surface.current?.focus(), [surface]);
  const texts = de.access[login.method];
  const isPassword = login.method === 'password';

  const submit = (event: FormEvent) => {
    event.preventDefault();
    const given = secret.trim();
    if (given === '' || isPending) return;
    setIsPending(true);
    setHasFailed(false);
    onAuthenticate(given)
      .then(() => setSecret(''))
      .catch(() => setHasFailed(true))
      .finally(() => setIsPending(false));
  };

  const problem = hasFailed ? de.access.failed : isPending ? null : refusalText(login);
  return (
    <form
      aria-label={texts.title}
      className="login"
      onSubmit={submit}
      ref={surface}
      role="dialog"
      tabIndex={-1}
    >
      <h1>{texts.title}</h1>
      {/* SAFETY: After an interruption a program may be running, and there is no stop here. */}
      {wasLoggedIn ? (
        <p className="note" data-tone="danger" role="alert">
          {de.connectionLost.hint}
        </p>
      ) : null}
      {isStopWaiting ? <p>{de.access.stopWaiting}</p> : null}
      <p>{texts.text}</p>
      <label className="field">
        <span>{texts.secret}</span>
        {/* SAFETY: At the machine not a password field. The browser would offer to save it, in a bubble
            that lies on „Stopp“ and swallows the first press. In the network there is no „Stopp“. */}
        <input
          autoCapitalize="none"
          autoComplete={isPassword ? 'current-password' : 'off'}
          className={isPassword ? undefined : 'login__secret'}
          onChange={(event) => setSecret(event.currentTarget.value)}
          spellCheck={false}
          type={isPassword ? 'password' : 'text'}
          value={secret}
        />
      </label>
      {problem === null ? null : (
        <p className="note" data-tone="danger" role="alert">
          {problem}
        </p>
      )}
      <TouchButton disabled={secret.trim() === '' || isPending} tone="primary" type="submit">
        {de.access.submit}
      </TouchButton>
    </form>
  );
}

function refusalText({ method, refusal }: LoginState): string | null {
  if (refusal === null) return null;
  return refusal.reason === 'locked'
    ? de.access.locked.replace('{duration}', formatDuration(refusal.locked_seconds ?? 0))
    : de.access[method].refused;
}
