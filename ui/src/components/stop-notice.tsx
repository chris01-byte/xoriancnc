import { de } from '../i18n/de';
import { useCover, useSettled } from '../state/press-guard';
import type { StopAction, StopNotice } from '../state/stop-courier';
import { StopButton } from './stop-button';
import { TouchButton } from './touch-button';

interface StopNoticeBarProps {
  /** Erst nach der Anmeldung kommt wieder ein Kommando an. */
  needsLogin: boolean;
  notice: StopNotice;
  onDismiss: () => void;
  /** `null`, wenn von hier aus gerade niemand anhalten kann. */
  onStop: ((action: StopAction) => void) | null;
}

/**
 * SAFETY: Says over everything else that a stop did not arrive, and what helps instead. It may
 * cover the „Stopp“ of the page, so it has its own, always in the corner. It never reaches the
 * „Stopp“ of a panel. „Gelesen“ waits until the operator has calmed down: Somebody who pressed once
 * a second dismissed the warning unread.
 */
export function StopNoticeBar({ needsLogin, notice, onDismiss, onStop }: StopNoticeBarProps) {
  const { action, reason, retrying, state } = notice;
  const surface = useCover<HTMLElement>();
  const isCalm = useSettled(state, 'calmMs');
  return (
    <section className="stop-notice" ref={surface} role="alert">
      <div className="stop-notice__text">
        <h2>{de.stopNotice[state][action]}</h2>
        <p className="stop-notice__estop">{de.stopNotice.useEstop}</p>
        {reason === null ? null : <p>{reason}</p>}
        {retrying ? (
          <p>{needsLogin ? de.stopNotice.retryingAfterLogin : de.stopNotice.retrying}</p>
        ) : null}
      </div>
      {retrying ? null : (
        <TouchButton className="stop-notice__dismiss" disabled={!isCalm} onClick={onDismiss}>
          {de.stopNotice.dismiss}
        </TouchButton>
      )}
      {onStop === null ? null : (
        <StopButton className="stop-notice__stop" onStop={() => onStop(action)}>
          {de.stopNotice.again[action]}
        </StopButton>
      )}
    </section>
  );
}
