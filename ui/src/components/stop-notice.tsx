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
 * cover the „Stopp“ of the page, so it has its own. That one stays at its place in the corner,
 * whatever the text says, and „Gelesen“ never comes to lie below the finger.
 */
export function StopNoticeBar({ needsLogin, notice, onDismiss, onStop }: StopNoticeBarProps) {
  const { action, reason, retrying, state } = notice;
  const surface = useCover<HTMLElement>();
  const isSettled = useSettled(state);
  return (
    <section className="stop-notice" ref={surface} role="alert">
      <div className="stop-notice__text">
        <h2>{de.stopNotice[state][action]}</h2>
        <p className="stop-notice__estop">{de.stopNotice.useEstop}</p>
        {reason === null ? null : <p>{reason}</p>}
        {retrying ? (
          <p>{needsLogin ? de.stopNotice.retryingAfterLogin : de.stopNotice.retrying}</p>
        ) : (
          <TouchButton disabled={!isSettled} onClick={onDismiss}>
            {de.stopNotice.dismiss}
          </TouchButton>
        )}
      </div>
      {onStop === null ? null : (
        <StopButton className="stop-notice__stop" onStop={() => onStop(action)}>
          {de.stopNotice.again[action]}
        </StopButton>
      )}
    </section>
  );
}
