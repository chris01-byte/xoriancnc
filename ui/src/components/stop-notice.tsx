import { de } from '../i18n/de';
import { useCover, useSettled } from '../state/press-guard';
import type { StopNotice } from '../state/stop-courier';
import { TouchButton } from './touch-button';

interface StopNoticeBarProps {
  /** Erst nach der Anmeldung kommt wieder ein Kommando an. */
  needsLogin: boolean;
  notice: StopNotice;
  onDismiss: () => void;
}

/**
 * Hinweis direkt unter der Kopfzeile, über allem anderen.
 *
 * SAFETY: Says that a stop did not arrive, and what helps instead. „Gelesen“ waits until the
 * operator has calmed down: Somebody who pressed once a second dismissed the warning unread.
 */
export function StopNoticeBar({ needsLogin, notice, onDismiss }: StopNoticeBarProps) {
  const { action, reason, retrying, state } = notice;
  const surface = useCover<HTMLElement>();
  const isCalm = useSettled(state, 'calmMs');
  return (
    <section className="stop-notice" ref={surface} role="alert">
      <div>
        <h2>{de.stopNotice[state][action]}</h2>
        <p className="stop-notice__estop">{de.stopNotice.useEstop}</p>
        {reason === null ? null : <p>{reason}</p>}
        {retrying ? (
          <p>{needsLogin ? de.stopNotice.retryingAfterLogin : de.stopNotice.retrying}</p>
        ) : null}
      </div>
      {retrying ? null : (
        <TouchButton disabled={!isCalm} onClick={onDismiss}>
          {de.stopNotice.dismiss}
        </TouchButton>
      )}
    </section>
  );
}
