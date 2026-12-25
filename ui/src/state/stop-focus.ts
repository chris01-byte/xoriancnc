import { useEffect, useState, type RefObject } from 'react';

const stopButton = '.stop-button';

/**
 * Lässt den Fokus von „Stopp“ auf das mitgehen, was sich über die Seite legt, und danach zurück.
 *
 * SAFETY: Whoever stops with the keyboard would otherwise press on without effect. If the focus was
 * anywhere else, the next key means something else, and must not stop the program.
 */
export function useStopFocus(layer: RefObject<HTMLElement | null>): void {
  // Schon beim Zeichnen, denn danach kann die Seite ihn verloren haben.
  const [before] = useState(() => document.activeElement?.closest<HTMLElement>(stopButton) ?? null);
  useEffect(() => {
    if (before === null) return undefined;
    const surface = layer.current;
    (surface?.querySelector<HTMLElement>(stopButton) ?? surface)?.focus({ preventScroll: true });
    return () => before.focus({ preventScroll: true });
  }, [before, layer]);
}
