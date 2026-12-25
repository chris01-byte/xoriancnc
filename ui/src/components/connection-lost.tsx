import { useEffect, useState } from 'react';

import { de, interpolate } from '../i18n/de';
import { formatWaiting } from '../i18n/format';
import { StopPanel } from './stop-panel';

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
  return (
    <StopPanel
      closesItself
      footer={<p>{de.connectionLost.retrying}</p>}
      onStop={onStop}
      role="alertdialog"
      title={de.connectionLost.title}
    >
      <p>
        {measuredAt === null
          ? de.connectionLost.never
          : interpolate(de.connectionLost.since, {
              duration: formatWaiting(Math.max(2, Math.round((now - measuredAt) / 1000))),
            })}
      </p>
      <p className="stop-panel__hint">{de.connectionLost.hint}</p>
    </StopPanel>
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
