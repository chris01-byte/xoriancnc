import { useEffect, useLayoutEffect, useRef, useState, type RefObject } from 'react';

import { leaveStops } from './remaining-stops';

/** Einstellbar für Tests, die nicht vom Drücken handeln. */
export const pressGuard = {
  /** So lange muss Ruhe sein, bis ein Druck wieder dem gelten kann, was gerade zu sehen ist. */
  quietMs: 700,
  /** Ebenso, wenn sich etwas von selbst geändert hat. Eine Hand kann noch dorthin unterwegs sein. */
  surpriseMs: 2000,
  /** So lange, bis auch jemand fertig ist, der langsam immer wieder auf „Stopp“ drückt. */
  calmMs: 3000,
  /** So lange muss jemand losgelassen haben, der gleich etwas Neues bestätigen will. */
  letGoMs: 1000,
};
type Wait = keyof typeof pressGuard;
/** Was so bald danach verschwindet, hat der Bediener selbst geschlossen. */
const ownDoingMs = 500;
const checkEveryMs = 50;

interface Press {
  pointerType: string;
  x: number;
  y: number;
}

/** Weiter kommt kein Finger, wenn der Browser beim Loslassen noch klicken soll. */
const tapPixels = 20;

interface Touched {
  x: number;
  y: number;
  /** Der Knopf, den der Finger berührt hat. */
  button: Element | null;
}
const touched = new Map<number, Touched>();
const buttonAt = (node: Node | null) =>
  (node instanceof Element ? node : node?.parentElement)?.closest('button') ?? null;

/**
 * Lass den Browser nur auf den Knopf klicken, den der Finger berührt hat.
 *
 * SAFETY: He clicks what lies below the finger when it is lifted. When a tool change is confirmed, the
 * dialog is gone by then. In the trial the program stood still again at once: „Pause“ lay there.
 */
function clickOnlyWhatWasTouched(event: TouchEvent): void {
  if (!event.cancelable) return; // Der Finger rollt gerade die Seite, dann folgt kein Klick.
  for (const { clientX, clientY, identifier } of event.changedTouches) {
    const began = touched.get(identifier);
    const below = buttonAt(document.elementFromPoint(clientX, clientY));
    if (began === undefined || below === null || below === began.button) continue;
    // Wer etwas zieht, etwa einen Regler, klickt nicht, und der muss das Loslassen erfahren.
    if (Math.hypot(clientX - began.x, clientY - began.y) <= tapPixels) event.preventDefault();
  }
}

/** Weiß, welche Finger und Maustasten gerade drücken, und wartet, bis sie ruhen. */
class Presses {
  private readonly held = new Map<number, Press>();
  /** Wer wissen will, wenn jemand losgelassen hat. */
  private readonly waiting = new Set<(press: Press) => void>();
  /** Wann zuletzt jemand etwas gedrückt oder getippt hat. */
  private actedAt = Number.NEGATIVE_INFINITY;

  public constructor() {
    const listen = (name: string, listener: (event: PointerEvent) => void) =>
      window.addEventListener(name, listener as EventListener, { capture: true, passive: true });
    listen('pointerdown', ({ clientX, clientY, isPrimary, pointerId, pointerType, target }) => {
      if (isPrimary) this.forget(pointerType); // Dann liegt kein früherer mehr auf.
      this.held.set(pointerId, { pointerType, x: clientX, y: clientY });
      // Einen Knopf trifft jetzt nur, wer anhält.
      const isLost = !(target instanceof Element && target.closest('button') !== null);
      if (document.body.dataset.guarded === 'true' && isLost) {
        document.body.dataset.guarded = 'pressed';
      }
    });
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
    const begin = ({ changedTouches, touches }: TouchEvent) => {
      if (touches.length === changedTouches.length) touched.clear(); // Sonst liegt nichts auf.
      for (const { clientX: x, clientY: y, identifier, target } of changedTouches) {
        touched.set(identifier, { x, y, button: buttonAt(target as Node) });
        // Am Ziel selbst: Ist es verschwunden, erfährt sonst niemand mehr vom Loslassen.
        target.addEventListener('touchend', clickOnlyWhatWasTouched as EventListener, {
          passive: false,
        });
      }
    };
    window.addEventListener('touchstart', begin, { capture: true, passive: true });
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
let guardWait: Wait = 'quietMs';

function guardPage(layer: HTMLElement | null, closesItself: boolean): void {
  endGuard();
  const place = layer?.getBoundingClientRect();
  if (closesItself && layer !== null) leaveStops(layer, pressGuard.surpriseMs);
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
      guardWait = 'quietMs';
      delete document.body.dataset.guarded;
    },
    ({ x, y }) =>
      places.some(
        ({ left, right, top, bottom }) => x >= left && x <= right && y >= top && y <= bottom,
      ),
    guardWait,
  );
}

/**
 * Für alles, was über der Seite liegt. Zurück kommt die `ref` für seine sichtbare Fläche. Verschwindet
 * es, nimmt die Seite kurz nur noch `StopButton` an. Wer dort weiterdrückt, wo es lag, verlängert das.
 * Mit `closesItself` verschwindet es nie durch einen Druck, und sein „Stopp“ bleibt noch stehen.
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
 * Sagt, ob das, was von selbst erschien, schon so lange zu sehen ist, dass es jemand gelesen haben
 * kann. Anders als bei `useSettled` genügt es, wer zuletzt gedrückt hat, kurz losgelassen zu haben.
 *
 * SAFETY: Whoever goes on holding does not read. In the trial he confirmed the next tool change as
 * well, and the spindle started without a tool.
 */
export function useReadable(): boolean {
  const [isReadable, setReadable] = useState(false);
  useEffect(() => {
    let cancel = () => undefined as void;
    const timer = setTimeout(() => {
      cancel = presses.whenQuiet(
        () => setReadable(true),
        () => true,
        'letGoMs',
      );
    }, pressGuard.surpriseMs - pressGuard.letGoMs);
    return () => {
      clearTimeout(timer);
      cancel();
    };
  }, []);
  return isReadable;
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
