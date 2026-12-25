import { useCallback, useLayoutEffect, useRef, useState } from 'react';
import type { PointerEvent as ReactPointerEvent, ReactNode } from 'react';

import { de } from '../i18n/de';
import { TouchButton } from './touch-button';

/** So lange ist der Knopf zu halten. */
const holdMs = 1000;
const tickMs = 50;
/** Mehr zählt kein Takt. */
const longestTickMs = 100;
const primaryButton = 1;

interface HoldButtonProps {
  children: ReactNode;
  disabled?: boolean;
  onHeld: () => void;
}

interface Finger {
  pointerId: number;
  x: number;
  y: number;
}

/**
 * Knopf, der erst wirkt, wenn ihn jemand eine Sekunde lang hält.
 *
 * SAFETY: For what sets spindle and axes going while a hand may still be in the machine. A sleeve, a
 * double click or a key do not trigger it, and whoever slips off begins anew.
 */
export function HoldButton({ children, disabled = false, onHeld }: HoldButtonProps) {
  const [heldMs, setHeldMs] = useState(0);
  const finger = useRef<Finger | null>(null);
  const timer = useRef<ReturnType<typeof setInterval>>(undefined);

  const letGo = useCallback(() => {
    clearInterval(timer.current);
    finger.current = null;
    setHeldMs(0);
  }, []);

  useLayoutEffect(() => {
    const letGoWhenHidden = () => {
      if (document.visibilityState === 'hidden') letGo();
    };
    // Danach meldet der Browser das Loslassen nicht mehr.
    window.addEventListener('blur', letGo);
    window.addEventListener('pagehide', letGo);
    document.addEventListener('visibilitychange', letGoWhenHidden);
    return () => {
      window.removeEventListener('blur', letGo);
      window.removeEventListener('pagehide', letGo);
      document.removeEventListener('visibilitychange', letGoWhenHidden);
      // SAFETY: A press only counts if the button could be pressed all the time.
      letGo();
    };
  }, [disabled, letGo]);

  const press = (event: ReactPointerEvent<HTMLButtonElement>) => {
    // SAFETY: Browsers report a finger on a disabled button as well. And with something else on the
    // screen already, nobody knows what this finger means.
    if (disabled || !event.isPrimary || event.button !== 0) return;
    const button = event.currentTarget;
    if (typeof button.setPointerCapture === 'function') button.setPointerCapture(event.pointerId);
    letGo();
    finger.current = { pointerId: event.pointerId, x: event.clientX, y: event.clientY };
    let held = 0;
    let before = performance.now();
    timer.current = setInterval(() => {
      const now = performance.now();
      // SAFETY: If the page hung, the release may still be on its way and arrive after this tick.
      held += Math.min(now - before, longestTickMs);
      before = now;
      if (finger.current === null || !isOn(button, finger.current)) {
        letGo();
      } else if (held < holdMs) {
        setHeldMs(held);
      } else {
        letGo();
        onHeld();
      }
    }, tickMs);
  };

  const follow = ({ buttons, clientX, clientY, currentTarget, pointerId }: ReactPointerEvent) => {
    if (finger.current?.pointerId !== pointerId) return;
    finger.current = { pointerId, x: clientX, y: clientY };
    // SAFETY: While another mouse button is held, letting go of this one reports only a move.
    if ((buttons & primaryButton) === 0 || !isOn(currentTarget, finger.current)) letGo();
  };

  return (
    <TouchButton
      className="hold-button"
      data-held={heldMs > 0 || undefined}
      disabled={disabled}
      onContextMenu={(event) => {
        event.preventDefault();
        // Langes Halten auf dem Touchscreen meldet dasselbe Ereignis, und dort ist es gewollt.
        if ((event.nativeEvent as Partial<PointerEvent>).pointerType !== 'touch') letGo();
      }}
      onLostPointerCapture={letGo}
      onPointerCancel={letGo}
      onPointerDown={press}
      onPointerMove={follow}
      onPointerUp={letGo}
      tone="primary"
    >
      <span
        aria-hidden="true"
        className="hold-button__fill"
        style={{ width: `${(heldMs / holdMs) * 100}%` }}
      />
      {children} <small>{de.common.hold}</small>
    </TouchButton>
  );
}

function isOn(element: Element, { x, y }: Finger): boolean {
  const { left, right, top, bottom } = element.getBoundingClientRect();
  return x >= left && x <= right && y >= top && y <= bottom;
}
