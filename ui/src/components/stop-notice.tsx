import { de } from '../i18n/de';
import type { StopNotice } from '../state/stop-courier';
import { TouchButton } from './touch-button';

interface StopNoticeBarProps {
  notice: StopNotice | null;
  onDismiss: () => void;
}

/** SAFETY: Says over everything else that a stop did not arrive, and what helps instead. */
export function StopNoticeBar({ notice, onDismiss }: StopNoticeBarProps) {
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
        <p>{de.stopNotice.retrying}</p>
      ) : (
        <TouchButton onClick={onDismiss}>{de.stopNotice.dismiss}</TouchButton>
      )}
    </section>
  );
}
