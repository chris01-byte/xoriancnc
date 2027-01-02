import { useEffect, useRef, type ReactNode } from 'react';
import { createPortal } from 'react-dom';

import { isEscape } from '../state/escape';
import { useDialogPlace } from '../state/frame';
import type { Tone } from '../state/machine-view';
import { useCover } from '../state/press-guard';

interface DialogProps {
  children: ReactNode;
  className?: string;
  /** Verschwindet mit dem Status und nicht mit einem Druck darin. */
  closesItself?: boolean;
  /** Ändert es sich, geht es um etwas anderes. Dann ist kein Knopf mehr vorgewählt. */
  content?: string | number | undefined;
  /** Was Esc außer dem Stopp bewirkt. Ohne lässt er sich nicht abbrechen. */
  onCancel?: () => void;
  title: string;
  tone?: Tone;
}

/**
 * Rahmen jedes Dialogs. Er liegt unter der Kopfzeile und sperrt alles andere, nur „Stopp“ nicht.
 *
 * SAFETY: No button of the dialog has the focus, nor has one of the page below it. So a key that
 * was meant for something else confirms nothing.
 */
export function Dialog({
  children,
  className,
  closesItself = false,
  content,
  onCancel,
  title,
  tone = 'neutral',
}: DialogProps) {
  const body = useRef<HTMLDivElement>(null);
  const surface = useCover<HTMLElement>(closesItself);
  const { isCovered, layer } = useDialogPlace();
  useEffect(() => {
    // SAFETY: Whoever stops with the keyboard goes on pressing, and must not press into the void.
    // Den Text und nicht den Rahmen: So rollen ihn auch die Tasten.
    if (!isCovered && document.activeElement?.closest('.stop') == null) body.current?.focus();
  }, [content, isCovered]);
  useEffect(() => {
    if (onCancel === undefined || isCovered) return undefined;
    // Nicht am Dialog selbst: Liegt der Fokus auf „Stopp“, bekäme er die Taste nicht.
    const cancel = (event: KeyboardEvent) => {
      if (isEscape(event)) onCancel();
    };
    window.addEventListener('keydown', cancel);
    return () => window.removeEventListener('keydown', cancel);
  }, [isCovered, onCancel]);
  const dialog = (
    <div
      aria-label={title}
      aria-modal="true"
      className="dialog-layer"
      inert={isCovered}
      role="dialog"
    >
      <section
        className={['dialog', className].filter(Boolean).join(' ')}
        data-tone={tone}
        ref={surface}
      >
        <h2 className="dialog__title">{title}</h2>
        <div className="dialog__body" ref={body} tabIndex={-1}>
          {children}
        </div>
      </section>
    </div>
  );
  return layer === null ? dialog : createPortal(dialog, layer);
}
