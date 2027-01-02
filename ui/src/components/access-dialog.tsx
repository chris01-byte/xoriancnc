import { useEffect, useState, type FormEvent, type ReactNode } from 'react';

import type { AccessMethod, AccessResponse } from '../api/protocol';
import { de, interpolate } from '../i18n/de';
import { formatDuration } from '../i18n/format';
import type { LoginState } from '../state/machine-store';
import { useCover } from '../state/press-guard';
import { useClock } from '../state/use-clock';
import { TouchButton } from './touch-button';

interface AccessDialogProps {
  login: LoginState;
  /** Der Hinweis auf einen Stopp, der auf die Anmeldung wartet. */
  notice?: ReactNode;
  onAuthenticate: (secret: string) => Promise<AccessResponse>;
  onType: (typed: string) => void;
  /** Steht außerhalb, damit es eine Unterbrechung beim Tippen übersteht. */
  typed: string;
  /** Ob dieses Gerät schon einmal angemeldet war. */
  wasLoggedIn: boolean;
}

/**
 * Verlangt, was der Zugang braucht: am Rechner den Schlüssel, im Netz das Kennwort (ADR-0028).
 * Beides geht nur an den Service.
 */
export function AccessDialog({
  login,
  notice = null,
  onAuthenticate,
  onType,
  typed,
  wasLoggedIn,
}: AccessDialogProps) {
  const [hasFailed, setHasFailed] = useState(false);
  const [isPending, setIsPending] = useState(false);
  const now = useClock();
  const surface = useCover<HTMLFormElement>();
  useEffect(() => {
    surface.current?.focus();
  }, [surface]);
  const texts = de.access[login.method];
  const isPassword = login.method === 'password';
  const lockedSeconds = login.lockedUntil === null ? 0 : (login.lockedUntil - now) / 1000;
  const isLocked = lockedSeconds > 0;

  const submit = (event: FormEvent) => {
    event.preventDefault();
    const secret = secretIn(typed, login.method);
    if (secret === '' || isPending || isLocked) return;
    setIsPending(true);
    setHasFailed(false);
    onAuthenticate(secret)
      .then(() => onType(''))
      .catch(() => setHasFailed(true))
      .finally(() => setIsPending(false));
  };

  const lockedText = isLocked
    ? interpolate(de.access.locked, { duration: formatDuration(lockedSeconds) })
    : null;
  const refusedText = login.refusal?.reason === 'invalid_secret' ? texts.refused : null;
  const problems = isPending ? [] : hasFailed ? [de.access.failed] : [refusedText, lockedText];
  return (
    <form
      aria-label={texts.title}
      className="login"
      onSubmit={submit}
      ref={surface}
      role="dialog"
      tabIndex={-1}
    >
      {notice}
      <h1>{texts.title}</h1>
      {/* SAFETY: After an interruption a program may be running, and there is no stop here. */}
      {wasLoggedIn && notice === null ? (
        <p className="note" data-tone="danger" role="alert">
          {de.connectionLost.hint}
        </p>
      ) : null}
      <p>{texts.text}</p>
      <label className="field">
        <span>{texts.secret}</span>
        {/* SAFETY: At the machine not a password field. The browser would offer to save it, in a bubble
            that lies on „Stopp“ and swallows the first press. In the network there is no „Stopp“. */}
        <input
          autoCapitalize="none"
          autoComplete={isPassword ? 'current-password' : 'off'}
          className={isPassword ? undefined : 'login__secret'}
          onChange={(event) => onType(event.currentTarget.value)}
          onPaste={(event) => {
            // Das Feld verschluckt Zeilenumbrüche. Dann klebte die nächste Zeile am Schlüssel.
            const key = isPassword ? null : keyIn(event.clipboardData.getData('text'));
            if (key === null) return;
            event.preventDefault();
            onType(key);
          }}
          spellCheck={false}
          type={isPassword ? 'password' : 'text'}
          value={typed}
        />
      </label>
      {problems.map((problem) =>
        problem === null ? null : (
          <p className="note" data-tone="danger" key={problem} role="alert">
            {problem}
          </p>
        ),
      )}
      {isLocked && login.retries ? <p>{de.access.retries}</p> : null}
      <TouchButton
        disabled={secretIn(typed, login.method) === '' || isPending || isLocked}
        tone="primary"
        type="submit"
      >
        {de.access.submit}
      </TouchButton>
    </form>
  );
}

/** Wer am Rechner statt des Schlüssels die ganze Adresse einfügt, meint dasselbe. */
function secretIn(typed: string, method: AccessMethod): string {
  return (method === 'access_key' ? keyIn(typed) : null) ?? typed.trim();
}

/** Finde den Schlüssel in einer Adresse, auch mitten im Text aus dem Terminal. */
function keyIn(text: string): string | null {
  return /#key=([\w-]+)/.exec(text)?.[1] ?? null;
}
