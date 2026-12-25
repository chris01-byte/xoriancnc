import { useEffect, useRef } from 'react';
import type { ReactNode } from 'react';

import { useCover } from '../state/press-guard';
import { useStopFocus } from '../state/stop-focus';

interface DialogProps {
  children: ReactNode;
  className?: string;
  /** Verschwindet mit dem Status und nicht mit einem Druck darin. */
  closesItself?: boolean;
  /** Ändert es sich, geht es um etwas anderes. Dann ist kein Knopf mehr vorgewählt. */
  content?: string | number | undefined;
  label: string;
}

/**
 * Rahmen jedes Dialogs. Er liegt über der Seite und nimmt ihr den Fokus.
 *
 * SAFETY: No button of the dialog has the focus, nor has one of the page below it. So a key that
 * was meant for something else confirms nothing. Only „Stopp“ passes it on to the one here.
 */
export function Dialog({ children, className, closesItself = false, content, label }: DialogProps) {
  const backdrop = useRef<HTMLDivElement>(null);
  const surface = useCover<HTMLElement>(closesItself);
  useEffect(() => {
    backdrop.current?.focus();
  }, [content]);
  useStopFocus(backdrop);
  return (
    <div
      aria-label={label}
      aria-modal="true"
      className="dialog-backdrop"
      ref={backdrop}
      role="dialog"
      tabIndex={-1}
    >
      <section className={['confirm-dialog', className].filter(Boolean).join(' ')} ref={surface}>
        {children}
      </section>
    </div>
  );
}
