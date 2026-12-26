import { de, interpolate, rejectionText } from '../i18n/de';
import { formatMoment } from '../i18n/format';
import type { Message, Rejection } from '../state/machine-store';
import { isOutrun, mostImportant, unreadMessages } from '../state/messages';

interface MessageLineProps {
  commandError: Rejection | null;
  messages: readonly Message[];
  onOpen: () => void;
  readUntil: string | null;
}

/** Zeile in der Kopfzeile mit dem, was gerade am wichtigsten ist. Ein Druck öffnet die Liste. */
export function MessageLine({ commandError, messages, onOpen, readUntil }: MessageLineProps) {
  const unread = unreadMessages(messages, readUntil);
  const message = mostImportant(messages, unread);
  const rejection =
    commandError !== null && !isOutrun(commandError, messages, unread) ? commandError : null;
  const severity = rejection === null ? (message?.event.severity ?? 'info') : 'error';
  const isUnread = rejection !== null || (message !== null && unread.includes(message));
  const shown =
    rejection !== null
      ? {
          at: rejection.at,
          text: interpolate(de.event.rejected, { reason: rejectionText(rejection) }),
        }
      : message !== null
        ? { at: message.event.timestamp, text: message.event.message }
        : null;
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
        {shown === null ? (
          de.event.noEvents
        ) : (
          <>
            <time dateTime={shown.at}>{formatMoment(shown.at, undefined, true)}</time>
            {shown.text}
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
