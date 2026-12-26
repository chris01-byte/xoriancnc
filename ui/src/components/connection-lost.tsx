import { de, interpolate } from '../i18n/de';
import { formatWaiting } from '../i18n/format';
import { useCover } from '../state/press-guard';
import { useClock } from '../state/use-clock';

interface ConnectionLostProps {
  /** Ob diese Seite aus dem Netz kam. */
  isFromNetwork?: boolean;
  /** Wann die letzten Werte gemessen wurden, `null`, wenn es noch nie welche gab. */
  measuredAt: number | null;
}

/**
 * Tafel über allem unter der Kopfzeile, sobald die Werte zu alt sind.
 *
 * SAFETY: Nothing on the page counts any more, only „Stopp“ above does. Whoever trusts an old
 * position moves the machine into something.
 */
export function ConnectionLost({ isFromNetwork = false, measuredAt }: ConnectionLostProps) {
  const now = useClock();
  const surface = useCover<HTMLElement>(true);
  return (
    <section
      aria-describedby="connection-lost-text"
      aria-label={de.connectionLost.title}
      aria-modal="true"
      className="lost"
      ref={surface}
      role="alertdialog"
    >
      <div id="connection-lost-text">
        <h1>{de.connectionLost.title}</h1>
        <p>
          {measuredAt === null
            ? de.connectionLost.never
            : interpolate(de.connectionLost.since, {
                duration: formatWaiting(Math.max(2, Math.round((now - measuredAt) / 1000))),
              })}
        </p>
        <p className="lost__hint">{de.connectionLost.hint}</p>
        <p>{de.connectionLost.retrying}</p>
        {/* SAFETY: Never at the machine. While the service is gone, reloading leaves an error page of
            the browser there, without „Stopp“. */}
        {isFromNetwork ? <p>{de.connectionLost.reload}</p> : null}
      </div>
    </section>
  );
}
