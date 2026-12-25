import { useEffect, useLayoutEffect, useState } from 'react';

/** Einstellbar für Tests, die nicht vom Drücken handeln. */
export const pressGuard = {
  /** So lange muss Ruhe sein, bis ein Druck wieder dem gelten kann, was gerade zu sehen ist. */
  quietMs: 700,
};
const checkEveryMs = 50;

/** Weiß, welche Finger und Maustasten gerade drücken und wann es zuletzt einer tat. */
class Presses {
  private readonly held = new Map<number, string>();
  private lastAt = Number.NEGATIVE_INFINITY;

  public constructor() {
    const listen = (name: string, listener: (event: PointerEvent) => void) =>
      window.addEventListener(name, listener as EventListener, { capture: true, passive: true });
    listen('pointerdown', ({ isPrimary, pointerId, pointerType }) => {
      if (isPrimary) this.forget(pointerType); // Dann liegt kein früherer mehr auf.
      this.held.set(pointerId, pointerType);
      this.lastAt = performance.now();
    });
    const release = ({ pointerId }: PointerEvent) => {
      this.held.delete(pointerId);
      this.lastAt = performance.now();
    };
    listen('pointerup', release);
    listen('pointercancel', release);
    listen('pointermove', ({ buttons, pointerId, pointerType }) => {
      // Losgelassen außerhalb des Fensters. Das meldet der Browser sonst nicht.
      if (pointerType === 'mouse' && buttons === 0) this.held.delete(pointerId);
    });
    window.addEventListener('blur', () => this.held.clear());
  }

  /** Rufe `callback`, sobald es seit `from` und seit dem letzten Druck lange genug ruhig war. */
  public whenQuiet(from: number, callback: () => void): () => void {
    const isQuiet = () =>
      this.held.size === 0 && performance.now() - Math.max(from, this.lastAt) >= pressGuard.quietMs;
    if (isQuiet()) {
      callback();
      return () => undefined;
    }
    const timer = setInterval(() => {
      if (isQuiet()) {
        clearInterval(timer);
        callback();
      }
    }, checkEveryMs);
    return () => clearInterval(timer);
  }

  private forget(type: string): void {
    for (const [id, known] of this.held) if (known === type) this.held.delete(id);
  }
}

const presses = new Presses();
let endGuard: () => void = () => undefined;

function guardPage(): void {
  endGuard();
  document.body.dataset.guarded = 'true';
  endGuard = presses.whenQuiet(performance.now(), () => {
    delete document.body.dataset.guarded;
  });
}

/**
 * Für alles, was über der Seite liegt. Verschwindet es, nimmt die Seite kurz nur noch „Stopp“ an.
 *
 * SAFETY: Whoever hammers on „Stopp“ goes on pressing when the panel with this button is gone, and a
 * finger that is still down clicks whatever lies below. In the trial that was a homing run of
 * 20 mm and a jog of 5 mm.
 */
export function useCover(isOpen = true): void {
  useLayoutEffect(() => (isOpen ? guardPage : undefined), [isOpen]);
}

/**
 * Sagt, ob `key` schon so lange zu sehen ist, dass ein Druck ihm gelten kann.
 *
 * SAFETY: The second press of a double click must not confirm what has only just appeared.
 */
export function useSettled(key: string | null): boolean {
  const [settled, setSettled] = useState<string | null>(null);
  useEffect(() => {
    if (key === null) return undefined;
    return presses.whenQuiet(performance.now(), () => setSettled(key));
  }, [key]);
  return key !== null && settled === key;
}
