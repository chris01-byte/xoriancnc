import { useEffect, useState } from 'react';

import { de, interpolate } from '../i18n/de';
import { formatWaiting } from '../i18n/format';
import { useCover } from '../state/press-guard';
import { StopButton } from './stop-button';

interface ConnectionLostProps {
  /** Wann die letzten Werte gemessen wurden, `null`, wenn es noch nie welche gab. */
  measuredAt: number | null;
  /** `null`, wenn von hier aus niemand bedienen darf. */
  onStop: (() => void) | null;
}

/**
 * Liegt über der ganzen Seite, sobald ihre Werte zu alt sind.
 *
 * SAFETY: Nothing on the page counts any more, only stopping does. Whoever trusts an old position
 * moves the machine into something.
 */
export function ConnectionLost({ measuredAt, onStop }: ConnectionLostProps) {
  const now = useClock();
  useCover();
  return (
    <section
      aria-describedby="connection-lost-hint"
      aria-label={de.connectionLost.title}
      className="connection-lost"
      role="alertdialog"
    >
      <h1>{de.connectionLost.title}</h1>
      <p>
        {measuredAt === null
          ? de.connectionLost.never
          : interpolate(de.connectionLost.since, {
              duration: formatWaiting(Math.max(2, Math.round((now - measuredAt) / 1000))),
            })}
      </p>
      <p className="connection-lost__hint" id="connection-lost-hint">
        {de.connectionLost.hint}
      </p>
      {onStop === null ? null : (
        <StopButton className="connection-lost__stop" onStop={onStop}>
          {de.execute.stop}
        </StopButton>
      )}
      <p>{de.connectionLost.retrying}</p>
    </section>
  );
}

/** Zähle die Sekunden mit, solange die Tafel zu sehen ist. */
function useClock(): number {
  const [now, setNow] = useState(() => performance.now());
  useEffect(() => {
    const timer = setInterval(() => setNow(performance.now()), 1000);
    return () => clearInterval(timer);
  }, []);
  return now;
}
