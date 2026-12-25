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
  /** `null`, wenn darunter schon ein großer Knopf dafür liegt oder keiner etwas nützt. */
  onStop: ((action: StopAction) => void) | null;
}

/**
 * SAFETY: Says over everything else that a stop did not arrive, and what helps instead. It may
 * cover the „Stopp“ of the page, so it has its own.
 */
export function StopNoticeBar({ needsLogin, notice, onDismiss, onStop }: StopNoticeBarProps) {
  const { action, reason, retrying, state } = notice;
  const surface = useCover<HTMLElement>();
  const isSettled = useSettled(state);
  return (
    <section className="stop-notice" ref={surface} role="alert">
      <h2>{de.stopNotice[state][action]}</h2>
      <p className="stop-notice__estop">{de.stopNotice.useEstop}</p>
      {reason === null ? null : <p>{reason}</p>}
      {retrying ? (
        <p>{needsLogin ? de.stopNotice.retryingAfterLogin : de.stopNotice.retrying}</p>
      ) : null}
      <div className="confirm-dialog__actions">
        {onStop === null ? null : (
          <StopButton onStop={() => onStop(action)}>{de.stopNotice.again[action]}</StopButton>
        )}
        {retrying ? null : (
          <TouchButton disabled={!isSettled} onClick={onDismiss}>
            {de.stopNotice.dismiss}
          </TouchButton>
        )}
      </div>
    </section>
  );
}
