import { useSyncExternalStore } from 'react';

/** Ein „Stopp“ von einer Tafel oder aus einem Dialog, die eben von selbst verschwunden sind. */
export interface RemainingStop {
  id: number;
  label: string;
  /** Genau dort lag es, und so groß war es. */
  style: { left: number; top: number; width: number; height: number; fontSize: string };
}

let stops: readonly RemainingStop[] = [];
/** So breit war der Bildschirm, als sie entstanden. */
let widthThen = 0;
let counted = 0;
const watchers = new Set<() => void>();

function show(changed: readonly RemainingStop[]): void {
  stops = changed;
  for (const notice of watchers) notice();
}

/**
 * Lass jedes „Stopp“ von `layer` noch so lange stehen, wo es lag.
 *
 * SAFETY: 50 ms after a tool change is confirmed the dialog is gone and the spindle starts. Whoever
 * reached for „Programm stoppen“ just then hit nothing, 17 times out of 17 in the trial (B-106).
 */
export function leaveStops(layer: HTMLElement, milliseconds: number): void {
  const remaining = [...layer.querySelectorAll<HTMLElement>('.stop-button')].map((button) => {
    const { left, top, width, height } = button.getBoundingClientRect();
    const { fontSize } = getComputedStyle(button);
    return {
      id: (counted += 1),
      label: button.textContent,
      style: { left, top, width, height, fontSize },
    };
  });
  if (remaining.length === 0) return;
  widthThen = window.innerWidth;
  show([...stops, ...remaining]);
  setTimeout(() => show(stops.filter((stop) => !remaining.includes(stop))), milliseconds);
}

/** Jedes „Stopp“, das gerade noch stehen bleibt. */
export function useRemainingStops(): readonly RemainingStop[] {
  return useSyncExternalStore(watch, () => stops);
}

/** Nach dem Drehen lägen sie woanders, zum Teil außerhalb des Bilds. */
function forgetWhenTurned(): void {
  if (stops.length > 0 && window.innerWidth !== widthThen) show([]);
}

function watch(notice: () => void): () => void {
  watchers.add(notice);
  window.addEventListener('resize', forgetWhenTurned);
  return () => {
    watchers.delete(notice);
    window.removeEventListener('resize', forgetWhenTurned);
    if (watchers.size === 0) stops = []; // Die Seite, zu der sie gehörten, ist weg.
  };
}
