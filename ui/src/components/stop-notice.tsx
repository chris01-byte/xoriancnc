import { de } from '../i18n/de';
import { useCover } from '../state/press-guard';
import type { StopNotice } from '../state/stop-courier';
import { TouchButton } from './touch-button';

interface StopNoticeBarProps {
  /** Erst nach der Anmeldung kommt wieder ein Kommando an. */
  needsLogin: boolean;
  notice: StopNotice | null;
  onDismiss: () => void;
}

/** SAFETY: Says over everything else that a stop did not arrive, and what helps instead. */
export function StopNoticeBar({ needsLogin, notice, onDismiss }: StopNoticeBarProps) {
  useCover(notice !== null);
  if (notice === null) {
    return null;
  }
  const { action, reason, retrying, state } = notice;
  return (
    <section className="stop-notice" role="alert">
      <h2>{de.stopNotice[state][action]}</h2>
      <p className="stop-notice__estop">{de.stopNotice.useEstop}</p>
      {reason === null ? null : <p>{reason}</p>}
      {retrying ? (
        <p>{needsLogin ? de.stopNotice.retryingAfterLogin : de.stopNotice.retrying}</p>
      ) : (
        <TouchButton onClick={onDismiss}>{de.stopNotice.dismiss}</TouchButton>
      )}
    </section>
  );
}
