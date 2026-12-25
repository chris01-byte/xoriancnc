import { useEffect, useState, type RefObject } from 'react';

const stopButton = '.stop-button';
/** Woher der Fokus kam, für jedes „Stopp“, das ihn von einem anderen bekommen hat. */
const origins = new WeakMap<HTMLElement, HTMLElement>();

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
    const target = surface?.querySelector<HTMLElement>(stopButton) ?? surface;
    if (target !== null) origins.set(target, before);
    target?.focus({ preventScroll: true });
    return () => {
      // Was sich darüber gelegt hat, war vielleicht selbst nur ein Dialog und ist jetzt weg.
      let home: HTMLElement | undefined = before;
      while (home !== undefined && !home.isConnected) home = origins.get(home);
      home?.focus({ preventScroll: true });
    };
  }, [before, layer]);
}
