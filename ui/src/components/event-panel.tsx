import type { RejectedCommandResponse } from '../api/protocol';
import { commandReasonText, de, eventTitle } from '../i18n/de';
import { formatMoment } from '../i18n/format';
import type { MachineStoreState } from '../state/machine-store';
import { TouchButton } from './touch-button';

interface EventPanelProps {
  state: MachineStoreState;
  onDismissCommandError: () => void;
}

/**
 * Warum LinuxCNC etwas nicht ausgeführt hat und welches Programm fehlt, weiß nur der Service. Alles
 * andere steht hier.
 */
function rejectionText({ reason, message }: RejectedCommandResponse): string {
  const namesTheCause = reason === 'not_executed' || reason === 'not_found';
  return namesTheCause && message ? message : commandReasonText(reason);
}

/** Zeigt die Meldungen des Service, die neueste zuerst, und übersetzte Kommandoablehnungen. */
export function EventPanel({ state, onDismissCommandError }: EventPanelProps) {
  const { commandError, messages } = state;

  return (
    <aside aria-label={de.event.title} className="event-panel">
      <h2>{de.event.title}</h2>
      {commandError ? (
        <div className="event-panel__rejection" role="alert">
          <strong>{de.event.commandRejected}</strong>
          <p>{rejectionText(commandError)}</p>
          <TouchButton aria-label={de.event.dismiss} onClick={onDismissCommandError}>
            {de.event.dismiss}
          </TouchButton>
        </div>
      ) : null}
      {messages.length === 0 ? <p>{de.event.noEvents}</p> : null}
      <ul className="event-panel__events">
        {messages.map(({ afterGap, event }) => (
          <li
            className={`event-panel__event event-panel__event--${event.severity}`}
            key={event.event_id}
          >
            <strong>{eventTitle(event)}</strong>
            <time dateTime={event.timestamp}>{formatMoment(event.timestamp, undefined, true)}</time>
            <span>{event.message}</span>
            {afterGap ? <em>{de.event.gap}</em> : null}
          </li>
        ))}
      </ul>
    </aside>
  );
}
