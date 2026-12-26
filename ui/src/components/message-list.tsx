import { de, eventTitle, interpolate, rejectionText } from '../i18n/de';
import { formatMoment } from '../i18n/format';
import type { Message, Rejection } from '../state/machine-store';
import { Dialog } from './dialog';
import { TouchButton } from './touch-button';

interface MessageListProps {
  commandError: Rejection | null;
  messages: readonly Message[];
  onClose: () => void;
  /** Wer nur zusieht, kommt nicht an das Protokoll. */
  readOnly?: boolean;
}

/** Alle Meldungen des Service, die neueste zuerst. */
export function MessageList({
  commandError,
  messages,
  onClose,
  readOnly = false,
}: MessageListProps) {
  return (
    <Dialog className="message-list" onCancel={onClose} title={de.event.title}>
      {commandError === null ? null : (
        <p className="note" data-tone="danger">
          <time dateTime={commandError.at}>{formatMoment(commandError.at, undefined, true)}</time>{' '}
          {interpolate(de.event.rejected, { reason: rejectionText(commandError) })}
        </p>
      )}
      {messages.length === 0 ? <p>{de.event.noEvents}</p> : null}
      <ul className="message-list__items">
        {messages.map(({ afterGap, event }) => (
          <li data-severity={event.severity} key={event.event_id}>
            <time dateTime={event.timestamp}>{formatMoment(event.timestamp, undefined, true)}</time>
            <strong>{eventTitle(event)}</strong>
            <span>
              {event.message}
              {event.original === undefined ? null : <small lang="en">{event.original}</small>}
            </span>
            {afterGap ? <em>{readOnly ? de.event.gapFromAfar : de.event.gap}</em> : null}
          </li>
        ))}
      </ul>
      <div className="dialog__actions">
        <TouchButton onClick={onClose}>{de.dialog.close}</TouchButton>
      </div>
    </Dialog>
  );
}
