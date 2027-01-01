import { useEffect, useLayoutEffect, useRef, useState, type RefObject } from 'react';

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

/** Sie lösen etwas aus, was gerade den Fokus hat, oder fahren eine Achse. */
const actingKeys = new Set([
  'Enter',
  ' ',
  'ArrowLeft',
  'ArrowRight',
  'ArrowUp',
  'ArrowDown',
  'PageUp',
  'PageDown',
]);

interface Press {
  /** `key` für eine Taste der Tastatur. Sie hat keinen Ort. */
  pointerType: string;
  x: number;
  y: number;
}

/** Jedes „Stopp“, das schon da war, als der Finger aufsetzte. */
const stopsBefore = new Map<number, ReadonlySet<Element>>();

/**
 * Lass das Loslassen nichts anhalten, was der Finger nie gemeint haben kann.
 *
 * SAFETY: The browser clicks what lies below the finger when it is lifted. When a tool change is
 * confirmed, the dialog is gone by then. In the trial the program stood still again at once: „Pause“
 * lay there. Whoever touched the edge of the next button and lifts the finger on „Stopp“ means it.
 */
function stopOnlyWhatWasThere(event: TouchEvent): void {
  if (!event.cancelable) return; // Der Finger rollt gerade die Seite, dann folgt kein Klick.
  for (const { clientX, clientY, identifier, target } of event.changedTouches) {
    const below = document.elementFromPoint(clientX, clientY)?.closest('.stop-button');
    if (below == null) continue;
    const isGone = !(target as Node).isConnected;
    if (isGone || stopsBefore.get(identifier)?.has(below) !== true) event.preventDefault();
  }
}

/** Ob jemand gerade schreibt. Dann ist nur die Eingabetaste mehr als ein Zeichen. */
function isTyping(target: EventTarget | null, key: string): boolean {
  if (target instanceof HTMLTextAreaElement) return true;
  const isText = target instanceof HTMLInputElement && ['text', 'password'].includes(target.type);
  return isText && key !== 'Enter';
}

/**
 * Verwirf einen Klick ohne Finger und Maus, solange die Seite nur noch `StopButton` annimmt.
 *
 * SAFETY: The browser clicks when the space bar is released, even if somebody has pressed „Stopp“ in
 * between. In the trial the MDI line ran 0.3 s after the stop.
 */
function dropLateClick(event: MouseEvent): void {
  if (document.body.dataset.guarded === undefined || event.detail !== 0) return;
  if (event.target instanceof Element && event.target.closest('.stop-button') !== null) return;
  event.preventDefault();
  event.stopPropagation();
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
    const touch = ({ changedTouches }: TouchEvent) => {
      const stops = new Set(document.querySelectorAll('.stop-button'));
      for (const { identifier, target } of changedTouches) {
        stopsBefore.set(identifier, stops);
        // Am Ziel selbst: Ist es verschwunden, erfährt sonst niemand mehr vom Loslassen.
        const listener = stopOnlyWhatWasThere as EventListener;
        target.addEventListener('touchend', listener, { passive: false });
      }
    };
    window.addEventListener('touchstart', touch, { capture: true, passive: true });
    const act = () => {
      this.actedAt = performance.now();
    };
    for (const name of ['pointerdown', 'pointerup', 'keydown']) {
      window.addEventListener(name, act, { capture: true, passive: true });
    }
    window.addEventListener('keydown', (event) => this.dropKey(event), true);
    window.addEventListener('click', dropLateClick, true);
  }

  /**
   * Verwirf eine Taste, solange die Seite nur noch `StopButton` annimmt.
   *
   * SAFETY: Whoever stops with Esc goes on hammering, too, and Enter is right beside it. It pressed
   * whatever had the focus.
   */
  private dropKey(event: KeyboardEvent): void {
    const { body } = document;
    if (body.dataset.guarded === undefined || !actingKeys.has(event.key)) return;
    const { target } = event;
    if (isTyping(target, event.key)) return;
    if (target instanceof Element && target.closest('.stop-button') !== null) return;
    event.preventDefault();
    event.stopPropagation();
    body.dataset.guarded = 'pressed';
    for (const notice of this.waiting) notice({ pointerType: 'key', x: NaN, y: NaN });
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
    ({ pointerType, x, y }) =>
      pointerType === 'key' ||
      places.some(
        ({ left, right, top, bottom }) => x >= left && x <= right && y >= top && y <= bottom,
      ),
    guardWait,
  );
}

/**
 * Nach „Stopp“ nimmt die Seite kurz nur noch `StopButton` an. Jeder weitere Druck verlängert das.
 *
 * SAFETY: Whoever presses „Stopp“ in fright goes on pressing, and not always on the button. In the
 * trial the fifth press, 30 px too low, ran the MDI line.
 */
export function guardAfterStop(): void {
  guardPage(null, false);
}

/**
 * Für alles, was über der Seite liegt. Zurück kommt die `ref` für seine sichtbare Fläche. Verschwindet
 * es, nimmt die Seite kurz nur noch `StopButton` an. Wer dort weiterdrückt, wo es lag, verlängert das.
 * Mit `closesItself` verschwindet es nie durch einen Druck.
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

/**
 * Sagt, ob `key` noch ist wie beim ersten Blick oder die Änderung schon jemand gelesen haben kann.
 *
 * SAFETY: The finger may be on its way to „T1 messen“ while somebody at a second screen names T2. What
 * was there from the beginning needs no such wait, for that there is `useSettled`.
 */
export function useUnsurprised(key: string): boolean {
  const [known, setKnown] = useState(key);
  const isRead = useSettled(key === known ? null : key, 'surpriseMs');
  if (isRead) setKnown(key);
  return key === known;
}
