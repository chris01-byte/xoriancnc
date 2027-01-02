import { de, eventTitle } from '../i18n/de';
import { formatMoment } from '../i18n/format';
import type { Message, Rejection } from '../state/machine-store';
import { rejectionLine } from '../state/messages';
import { Dialog } from './dialog';
import { TouchButton } from './touch-button';

interface MessageListProps {
  messages: readonly Message[];
  onClose: () => void;
  /** Wer nur zusieht, kommt nicht an das Protokoll. */
  readOnly?: boolean;
  /** Die neueste zuerst. */
  rejections: readonly Rejection[];
}

/** Alle Meldungen des Service, die neueste zuerst. */
export function MessageList({ messages, onClose, readOnly = false, rejections }: MessageListProps) {
  return (
    <Dialog className="message-list" onCancel={onClose} title={de.event.title}>
      {rejections.map((rejection) => (
        <p className="note" data-tone="danger" key={rejection.about ?? 'command'}>
          <time dateTime={rejection.at}>{formatMoment(rejection.at, undefined, true)}</time>{' '}
          {rejectionLine(rejection)}
        </p>
      ))}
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
