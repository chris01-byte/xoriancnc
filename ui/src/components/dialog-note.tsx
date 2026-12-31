import type { ReactNode } from 'react';

interface DialogNoteProps {
  children: ReactNode;
  tone: 'action' | 'caution' | 'danger';
}

/**
 * Was in einem offenen Dialog dazukommt, etwa eine Absage. Es rollt ins Bild, sobald es erscheint. Soll
 * es das noch einmal tun, braucht es einen neuen `key`.
 *
 * SAFETY: On a low screen it stood below the keys, and they seemed to do nothing. Or somebody pressed
 * without having seen that the axis had moved (B-313, B-320, B-321).
 */
export function DialogNote({ children, tone }: DialogNoteProps) {
  return (
    <p
      className="note"
      data-tone={tone}
      ref={bringIntoView}
      role={tone === 'danger' ? 'alert' : 'status'}
    >
      {children}
    </p>
  );
}

function bringIntoView(note: HTMLElement | null): void {
  note?.scrollIntoView({ block: 'nearest' });
}
