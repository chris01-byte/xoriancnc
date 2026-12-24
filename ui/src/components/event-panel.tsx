import type { RejectedCommandResponse } from '../api/protocol';
import { commandReasonText, de, eventNameText } from '../i18n/de';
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

/** Zeigt vom Service gelieferte Ereignisse und übersetzte Kommandoablehnungen. */
export function EventPanel({ state, onDismissCommandError }: EventPanelProps) {
  const { commandError, events } = state;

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
      {events.length === 0 ? <p>{de.event.noEvents}</p> : null}
      <ul className="event-panel__events">
        {events.map((event) => (
          <li
            className={`event-panel__event event-panel__event--${event.severity}`}
            key={event.event_id}
          >
            <strong>{eventNameText(event.name)}</strong>
            <span>{event.message}</span>
          </li>
        ))}
      </ul>
    </aside>
  );
}
