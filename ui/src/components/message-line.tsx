import type { RejectedCommandResponse } from '../api/protocol';
import { de, interpolate, rejectionText } from '../i18n/de';
import { formatMoment } from '../i18n/format';
import type { Message } from '../state/machine-store';
import { mostImportant, unreadMessages } from '../state/messages';

interface MessageLineProps {
  commandError: RejectedCommandResponse | null;
  messages: readonly Message[];
  onOpen: () => void;
  readUntil: string | null;
}

/** Zeile in der Kopfzeile mit dem, was gerade am wichtigsten ist. Ein Druck öffnet die Liste. */
export function MessageLine({ commandError, messages, onOpen, readUntil }: MessageLineProps) {
  const unread = unreadMessages(messages, readUntil);
  const shown = mostImportant(messages, unread);
  const severity = commandError === null ? (shown?.event.severity ?? 'info') : 'error';
  const isUnread = commandError !== null || (shown !== null && unread.includes(shown));
  return (
    <button
      className="message-line"
      data-severity={isUnread ? severity : 'info'}
      onClick={onOpen}
      type="button"
    >
      <span
        className="message-line__text"
        role={isUnread && severity === 'error' ? 'alert' : undefined}
      >
        {commandError !== null ? (
          interpolate(de.event.rejected, { reason: rejectionText(commandError) })
        ) : shown === null ? (
          de.event.noEvents
        ) : (
          <>
            <time dateTime={shown.event.timestamp}>
              {formatMoment(shown.event.timestamp, undefined, true)}
            </time>
            {shown.event.message}
          </>
        )}
      </span>
      <strong>
        {unread.length === 0
          ? de.event.title
          : unread.length === 1
            ? de.event.oneUnread
            : interpolate(de.event.unread, { count: unread.length })}
      </strong>
    </button>
  );
}
