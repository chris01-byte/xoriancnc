import { useEffect, useLayoutEffect, useRef, useState, type RefObject } from 'react';

/** Einstellbar für Tests, die nicht vom Drücken handeln. */
export const pressGuard = {
  /** So lange muss Ruhe sein, bis ein Druck wieder dem gelten kann, was gerade zu sehen ist. */
  quietMs: 700,
  /** Ebenso, wenn sich etwas von selbst geändert hat. Eine Hand kann noch dorthin unterwegs sein. */
  surpriseMs: 2000,
  /** So lange, bis auch jemand fertig ist, der langsam immer wieder auf „Stopp“ drückt. */
  calmMs: 3000,
};
type Wait = keyof typeof pressGuard;
/** Was so bald danach verschwindet, hat der Bediener selbst geschlossen. */
const ownDoingMs = 500;
const checkEveryMs = 50;
/** So dicht folgt `touchstart` auf `pointerdown`, wenn beide denselben Finger meinen. */
export const sameTouchMs = 30;

interface Press {
  pointerType: string;
  x: number;
  y: number;
}

/** Weiß, welche Finger und Maustasten gerade drücken, und wartet, bis sie ruhen. */
class Presses {
  private readonly held = new Map<number, Press>();
  /** Wer wissen will, wenn jemand losgelassen hat. */
  private readonly waiting = new Set<(press: Press) => void>();
  /** Wann zuletzt jemand etwas gedrückt oder getippt hat. */
  private actedAt = Number.NEGATIVE_INFINITY;
  private pointerDownAt = Number.NEGATIVE_INFINITY;

  public constructor() {
    const listen = (name: string, listener: (event: PointerEvent) => void) =>
      window.addEventListener(name, listener as EventListener, { capture: true, passive: true });
    listen('pointerdown', (event) => {
      const { clientX, clientY, isPrimary, pointerId, pointerType, target, timeStamp } = event;
      if (isPrimary) this.forget(pointerType); // Dann liegt kein früherer mehr auf.
      this.held.set(pointerId, { pointerType, x: clientX, y: clientY });
      this.pointerDownAt = timeStamp;
      pressBesides(event, target);
    });
    window.addEventListener(
      'touchstart',
      ({ changedTouches, target, timeStamp }) => {
        // Verschiebt ein anderer Finger gerade die Seite, meldet der Browser keinen Zeiger.
        if (timeStamp - this.pointerDownAt <= sameTouchMs) return;
        for (const touch of changedTouches) pressBesides(touch, target);
      },
      { capture: true, passive: true },
    );
    const release = ({ pointerId }: PointerEvent) => {
      const press = this.held.get(pointerId);
      this.held.delete(pointerId);
      if (press !== undefined) for (const notice of this.waiting) notice(press);
    };
    listen('pointerup', release);
    listen('pointercancel', release);
    listen('pointermove', ({ buttons, pointerId, pointerType }) => {
      // Losgelassen außerhalb des Fensters. Das meldet der Browser sonst nicht.
      if (pointerType === 'mouse' && buttons === 0) this.held.delete(pointerId);
    });
    window.addEventListener('blur', () => this.held.clear());
    const act = () => {
      this.actedAt = performance.now();
    };
    for (const name of ['pointerdown', 'pointerup', 'keydown']) {
      window.addEventListener(name, act, { capture: true, passive: true });
    }
  }

  /** Ob außer dem jüngsten Druck noch einer anhält. */
  public areSeveral(): boolean {
    return this.held.size > 1;
  }

  /** Ob jemand eben erst etwas getan hat. */
  public hasJustActed(): boolean {
    return performance.now() - this.actedAt < ownDoingMs;
  }

  /**
   * Rufe `callback`, sobald es von jetzt an lange genug ruhig war. Mit `matters` stören nur die
   * Drücke, auf die es ankommt, und alle, die schon begonnen haben.
   */
  public whenQuiet(
    callback: () => void,
    matters: (press: Press) => boolean,
    wait: Wait = 'quietMs',
  ): () => void {
    const begun = new Set(this.held.values());
    const disturbs = (press: Press) => begun.has(press) || matters(press);
    let since = performance.now();
    const isQuiet = () =>
      performance.now() - since >= pressGuard[wait] && ![...this.held.values()].some(disturbs);
    if (isQuiet()) {
      callback();
      return () => undefined;
    }
    const notice = (press: Press) => {
      if (disturbs(press)) since = performance.now();
    };
    this.waiting.add(notice);
    const cancel = () => {
      this.waiting.delete(notice);
      clearInterval(timer);
    };
    const timer = setInterval(() => {
      if (isQuiet()) {
        cancel();
        callback();
      }
    }, checkEveryMs);
    return cancel;
  }

  private forget(type: string): void {
    for (const [id, { pointerType }] of this.held) if (pointerType === type) this.held.delete(id);
  }
}

const presses = new Presses();
let endGuard: () => void = () => undefined;
type Place = Pick<DOMRect, 'left' | 'right' | 'top' | 'bottom'>;
const everywhere: Place = { left: -Infinity, right: Infinity, top: -Infinity, bottom: Infinity };
/** Wo überall etwas lag, seit es zuletzt ruhig war. */
let places: Place[] = [];
/** Und wo darin „Stopp“ lag. */
let stopPlaces: Place[] = [];
let stopInstead: () => void = () => undefined;
let guardWait: Wait = 'quietMs';

function isIn({ left, right, top, bottom }: Place, x: number, y: number): boolean {
  return x >= left && x <= right && y >= top && y <= bottom;
}

/** Ein Druck, solange die Seite geschützt ist. Einen Knopf trifft er nur, wenn der anhält. */
function pressBesides(
  { clientX, clientY }: { clientX: number; clientY: number },
  target: EventTarget | null,
): void {
  const isOnButton = target instanceof Element && target.closest('button') !== null;
  if (document.body.dataset.guarded === undefined || isOnButton) return;
  // SAFETY: Whoever presses where „Stopp“ was a moment ago means „Stopp“. 50 ms after a tool change
  // is confirmed the dialog is gone and the spindle starts. In the trial 17 of 17 presses were lost.
  // Die geschützte Seite selbst ist nicht zu treffen, siehe global.css. Was darüber liegt, schon.
  const isOnPage = !(target instanceof Element && target.closest('.app-shell') !== null);
  if (isOnPage && stopPlaces.some((place) => isIn(place, clientX, clientY))) {
    stopInstead();
  } else {
    document.body.dataset.guarded = 'pressed';
  }
}

/**
 * Sagt, wie die Seite anhält, wenn jemand dorthin drückt, wo „Stopp“ eben noch lag. Zurück kommt,
 * was das beendet.
 */
export function whenStopIsGone(stop: () => void): () => void {
  stopInstead = stop;
  return () => {
    stopInstead = () => undefined;
  };
}

function guardPage(layer: HTMLElement | null, closesItself: boolean): void {
  endGuard();
  const place = layer?.getBoundingClientRect();
  for (const button of layer?.querySelectorAll('.stop-button') ?? []) {
    stopPlaces.push(button.getBoundingClientRect());
  }
  // SAFETY: Several layers may go one after the other. Whoever goes on pressing means one of them.
  // Without a size nobody knows where it was.
  places.push(place === undefined || place.width === 0 ? everywhere : place);
  // SAFETY: A panel may flash up for a moment only, and whoever saw it reaches for its „Stopp“. In the
  // trial the finger came a second later and started a jog.
  if (closesItself || !presses.hasJustActed()) guardWait = 'surpriseMs';
  document.body.dataset.guarded = 'true';
  endGuard = presses.whenQuiet(
    () => {
      places = [];
      stopPlaces = [];
      guardWait = 'quietMs';
      delete document.body.dataset.guarded;
    },
    ({ x, y }) => places.some((lay) => isIn(lay, x, y)),
    guardWait,
  );
}

/**
 * Für alles, was über der Seite liegt. Zurück kommt die `ref` für seine sichtbare Fläche. Verschwindet
 * es, nimmt die Seite kurz nur noch `StopButton` an. Wer dort weiterdrückt, wo es lag, verlängert das.
 * Mit `closesItself` verschwindet es nie mit dem Druck selbst, auch wenn eben jemand gedrückt hat.
 *
 * SAFETY: Whoever hammers on a button goes on pressing when the dialog with this button is gone, and
 * a finger that is still down clicks whatever lies below. In the trial that was a homing run of
 * 20 mm and a jog of 5 mm.
 */
export function useCover<Layer extends HTMLElement>(closesItself = false): RefObject<Layer | null> {
  const surface = useRef<Layer>(null);
  useLayoutEffect(() => {
    const layer = surface.current;
    return () => guardPage(layer, closesItself);
  }, [closesItself]);
  return surface;
}

/** Ob gerade noch etwas anderes auf dem Bildschirm liegt oder eine Taste der Maus gedrückt ist. */
export function areSeveralPressing(): boolean {
  return presses.areSeveral();
}

/**
 * Sagt, ob `key` schon so lange zu sehen ist, dass es jemand gelesen haben kann. Anders als bei
 * `useSettled` verlängern Drücke das nicht. Das genügt nur vor einem Knopf, der zu halten ist.
 */
export function useReadable(key: string): boolean {
  const [readable, setReadable] = useState<string | null>(null);
  useEffect(() => {
    const timer = setTimeout(() => setReadable(key), pressGuard.surpriseMs);
    return () => {
      clearTimeout(timer);
      setReadable(null);
    };
  }, [key]);
  return readable === key;
}

/**
 * Sagt, ob `key` schon so lange zu sehen ist, dass ein Druck ihm gelten kann.
 *
 * SAFETY: The second press of a double click must not confirm what has only just appeared.
 */
export function useSettled(key: string | null, wait: Wait = 'quietMs'): boolean {
  const [settled, setSettled] = useState<string | null>(null);
  useEffect(() => {
    if (key === null) return undefined;
    const cancel = presses.whenQuiet(
      () => setSettled(key),
      () => true,
      wait,
    );
    return () => {
      cancel();
      setSettled(null);
    };
  }, [key, wait]);
  return key !== null && settled === key;
}
