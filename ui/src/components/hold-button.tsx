import { useLayoutEffect, useRef, useState } from 'react';
import type { CSSProperties, PointerEvent as ReactPointerEvent, ReactNode } from 'react';

import { de } from '../i18n/de';
import { isEscape } from '../state/escape';
import { areSeveralPressing } from '../state/press-guard';
import { TouchButton } from './touch-button';

/** So lange ist der Knopf zu halten. */
const holdMs = 1000;
const tickMs = 50;
/** Mehr zählt kein Takt. */
const longestTickMs = 100;
const primaryButton = 1;

interface HoldButtonProps {
  children: ReactNode;
  className?: string;
  disabled?: boolean;
  onHeld: () => void;
  style?: CSSProperties;
  /** Steht statt des Hinweises unter der Beschriftung. */
  underway?: string | undefined;
}

/**
 * Knopf, der erst wirkt, wenn ihn jemand eine Sekunde lang hält.
 *
 * SAFETY: For what sets spindle and axes going while a hand may still be in the machine. A sleeve, a
 * double click or a key do not trigger it, and whoever slips off begins anew.
 */
export function HoldButton({
  children,
  className,
  disabled = false,
  onHeld,
  style,
  underway,
}: HoldButtonProps) {
  const [heldMs, setHeldMs] = useState(0);
  /** Was unter der Beschriftung steht. Sonst weiß niemand, warum ein Druck nichts bewirkt. */
  const [hint, setHint] = useState<keyof typeof de.hold>('long');
  const letGo = useRef<() => void>(() => undefined);

  // SAFETY: A press only counts if the button could be pressed all the time.
  useLayoutEffect(() => () => letGo.current(), [disabled]);

  const press = (event: ReactPointerEvent<HTMLButtonElement>) => {
    if (event.button !== 0) return;
    // SAFETY: Browsers report a finger on a disabled button as well. And with something else on the
    // screen already, nobody knows what this finger means.
    if (!event.isPrimary || areSeveralPressing()) setHint('alone');
    else if (disabled) setHint('early');
    else {
      setHint('long');
      letGo.current = follow(event.currentTarget, event, {
        onHeld,
        onOther: () => setHint('alone'),
        onProgress: setHeldMs,
      });
    }
  };

  return (
    <TouchButton
      className={['hold-button', className].filter(Boolean).join(' ')}
      data-held={heldMs > 0 || undefined}
      disabled={disabled}
      // Langes Halten mit Finger oder Stift meldet der Browser auch als Wunsch nach einem Menü.
      onContextMenu={(event) => event.preventDefault()}
      onPointerDown={press}
      style={style}
      tone={className === undefined ? 'primary' : 'default'}
    >
      <span
        aria-hidden="true"
        className="hold-button__fill"
        style={{ width: `${(heldMs / holdMs) * 100}%` }}
      />
      <span className="hold-button__label">{children}</span>{' '}
      <small>{underway ?? de.hold[hint]}</small>
    </TouchButton>
  );
}

interface Listeners {
  onHeld: () => void;
  /** Noch etwas berührt den Bildschirm. */
  onOther: () => void;
  onProgress: (heldMs: number) => void;
}

/**
 * Verfolge einen Druck, bis er lange genug war oder etwas dazwischenkommt. Zurück kommt, was ihn
 * beendet.
 *
 * SAFETY: It listens on the window and not on the button. A release somewhere else would otherwise
 * go unnoticed, and the clock would run on to the end.
 */
function follow(
  button: HTMLButtonElement,
  { clientX, clientY, pointerId }: { clientX: number; clientY: number; pointerId: number },
  { onHeld, onOther, onProgress }: Listeners,
): () => void {
  // SAFETY: First of all. Outside of the window we only learn like this that somebody let go. If the
  // browser refuses, because the finger is gone again, the clock must not start.
  try {
    if (typeof button.setPointerCapture === 'function') button.setPointerCapture(pointerId);
  } catch {
    return () => undefined;
  }
  const listening = new AbortController();
  const listen = <Name extends keyof WindowEventMap>(
    name: Name,
    listener: (event: WindowEventMap[Name]) => void,
  ) => {
    const options = { capture: true, passive: true, signal: listening.signal };
    window.addEventListener(name, listener, options);
  };
  const end = () => {
    clearInterval(timer);
    listening.abort();
    onProgress(0);
  };

  let place = { x: clientX, y: clientY };
  const isOnButton = () => {
    const { left, right, top, bottom } = button.getBoundingClientRect();
    return place.x >= left && place.x <= right && place.y >= top && place.y <= bottom;
  };
  let held = 0;
  let before = performance.now();
  const timer = setInterval(() => {
    const now = performance.now();
    // SAFETY: If the page hung, the release may still be on its way and arrive after this tick.
    held += Math.min(now - before, longestTickMs);
    before = now;
    if (!isOnButton()) {
      end();
    } else if (held < holdMs) {
      onProgress(held);
    } else {
      end();
      onHeld();
    }
  }, tickMs);

  listen('pointermove', (event) => {
    if (event.pointerId !== pointerId) return;
    place = { x: event.clientX, y: event.clientY };
    // SAFETY: While another mouse button is held, letting go of this one reports only a move.
    if ((event.buttons & primaryButton) === 0 || !isOnButton()) end();
  });
  for (const name of ['pointerup', 'pointercancel', 'lostpointercapture'] as const) {
    listen(name, end);
  }
  // SAFETY: A forearm touches the screen at more than one place. And if the browser swallowed the
  // release, the next press begins anew.
  listen('pointerdown', () => {
    end();
    onOther();
  });
  // SAFETY: „Stopp“ ends it, on the keyboard as well. The clock ran on, and „Fortsetzen“ went out
  // right after the stop.
  listen('keydown', (event) => {
    if (isEscape(event)) end();
  });
  // Danach meldet der Browser das Loslassen nicht mehr.
  listen('blur', ({ target }) => {
    // Mit der Maus wandert beim Drücken auch der Fokus. Gemeint ist nur das ganze Fenster.
    if (!(target instanceof Element)) end();
  });
  listen('pagehide', end);
  listen('contextmenu', (event) => {
    // Bei Finger und Stift gehört es zum Halten.
    const { pointerType } = event as Partial<PointerEvent>;
    if (pointerType !== 'touch' && pointerType !== 'pen') end();
  });
  listen('visibilitychange' as 'blur', () => {
    if (document.visibilityState === 'hidden') end();
  });
  return end;
}
