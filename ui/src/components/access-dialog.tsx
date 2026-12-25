import { useEffect, useState, type FormEvent } from 'react';

import type { AccessResponse, AccessRole } from '../api/protocol';
import { de } from '../i18n/de';
import { useCover } from '../state/press-guard';
import { TouchButton } from './touch-button';

interface AccessDialogProps {
  /** Ein Stopp wartet darauf, dass jemand sich als „Bedienen“ anmeldet. */
  isStopWaiting?: boolean;
  /** Womit dieses Gerät zuletzt angemeldet war, `null` beim ersten Mal. */
  lastRole: AccessRole | null;
  onAuthenticate: (role: AccessRole, pin: string) => Promise<AccessResponse>;
}

/** LAN-Anmeldung, die den PIN ausschließlich an den WebSocket-Handshake gibt. */
export function AccessDialog({
  isStopWaiting = false,
  lastRole,
  onAuthenticate,
}: AccessDialogProps) {
  const [chosen, setChosen] = useState<AccessRole>(lastRole ?? 'observer');
  // SAFETY: Whoever goes on pressing „Stopp“ hits „Beobachten“ here, and an observer cannot stop.
  // It stays like this when the stop expires, else the choice jumps below somebody who is typing.
  const [isOperatorOnly, setIsOperatorOnly] = useState(isStopWaiting);
  if (isStopWaiting && !isOperatorOnly) setIsOperatorOnly(true);
  const role = isOperatorOnly ? 'operator' : chosen;
  const [pin, setPin] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);
  const surface = useCover<HTMLFormElement>();
  useEffect(() => surface.current?.focus(), [surface]);

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (pin.length === 0 || pending) return;
    setPending(true);
    setError(null);
    void onAuthenticate(role, pin)
      .then((response) => {
        setPin('');
        if (response.status === 'rejected') setError(de.access.invalidPin);
      })
      .catch(() => setError(de.access.failed))
      .finally(() => setPending(false));
  };

  return (
    <form
      aria-label={de.access.title}
      className="login"
      onSubmit={submit}
      ref={surface}
      role="dialog"
      tabIndex={-1}
    >
      <h1>{de.access.title}</h1>
      {/* SAFETY: After an interruption a program may be running, and there is no stop here. */}
      {lastRole === null ? null : (
        <p className="note" data-tone="danger" role="alert">
          {de.connectionLost.hint}
        </p>
      )}
      <p>
        {isStopWaiting
          ? de.access.textForStop
          : isOperatorOnly
            ? de.access.textAsOperator
            : de.access.text}
      </p>
      {isOperatorOnly ? null : (
        <fieldset>
          <legend>{de.access.role}</legend>
          <label>
            <input
              checked={role === 'observer'}
              onChange={() => setChosen('observer')}
              type="radio"
            />
            {de.access.observer}
          </label>
          <label>
            <input
              checked={role === 'operator'}
              onChange={() => setChosen('operator')}
              type="radio"
            />
            {de.access.operator}
          </label>
        </fieldset>
      )}
      <label>
        <span>{de.access.pin}</span>
        {/* SAFETY: Not a password field. The browser would offer to save it, in a bubble that lies on
            „Stopp“ and swallows the first press. */}
        <input
          autoComplete="off"
          className="login__pin"
          inputMode="numeric"
          onChange={(event) => setPin(event.currentTarget.value)}
          spellCheck={false}
          type="text"
          value={pin}
        />
      </label>
      {error === null ? null : (
        <p className="note" data-tone="danger" role="alert">
          {error}
        </p>
      )}
      <TouchButton disabled={pin.length === 0 || pending} tone="primary" type="submit">
        {de.access.submit}
      </TouchButton>
    </form>
  );
}
