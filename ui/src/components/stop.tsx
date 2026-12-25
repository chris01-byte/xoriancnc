import { useEffect, useRef } from 'react';

import { de } from '../i18n/de';
import { isEscape } from '../state/escape';
import { guardAround } from '../state/press-guard';
import { StopButton } from './stop-button';

interface StopProps {
  /** Der Druck ist angekommen oder unterwegs, die Maschine hat ihn noch nicht ausgeführt. */
  isUnderway: boolean;
  onStop: () => void;
}

/** So dicht folgen die Ereignisse aufeinander, die ein einziger Druck auslöst. */
const samePressMs = 60;

/**
 * Das eine „Stopp“. Es liegt im festen Rahmen, über allem anderen (ADR-0035).
 *
 * SAFETY: There is only this one, always at the same place. In LP-5 and LP-6 panels and dialogs had
 * their own, and every time one of them went away by itself somebody pressed into the void.
 */
export function Stop({ isUnderway, onStop }: StopProps) {
  const place = useRef<HTMLDivElement>(null);
  const stop = useRef(onStop);
  useEffect(() => {
    stop.current = () => {
      // Wer in der Aufregung weiterdrückt und danebentrifft, soll nichts in Gang setzen.
      if (place.current !== null) guardAround(place.current);
      onStop();
    };
  }, [onStop]);

  useEffect(() => {
    let pressedAt = Number.NEGATIVE_INFINITY;
    // SAFETY: Whatever the browser reports as hit. While somebody holds a mouse button in the
    // preview, it sends every further press there, even one on „Stopp“.
    const pressOnArea = (event: Event) => {
      const area = place.current;
      if (area === null || (event.target instanceof Node && area.contains(event.target))) return;
      if (event.timeStamp - pressedAt < samePressMs || !isInside(area, event)) return;
      pressedAt = event.timeStamp;
      stop.current();
    };
    // SAFETY: Always, also while typing. In AXIS, the interface of LinuxCNC, it is the same key.
    const pressEscape = (event: KeyboardEvent) => {
      if (isEscape(event) && !event.repeat) stop.current();
    };
    const names = ['pointerdown', 'mousedown', 'touchstart'];
    const options = { capture: true, passive: true };
    for (const name of names) window.addEventListener(name, pressOnArea, options);
    window.addEventListener('keydown', pressEscape, true);
    return () => {
      for (const name of names) window.removeEventListener(name, pressOnArea, true);
      window.removeEventListener('keydown', pressEscape, true);
    };
  }, []);

  return (
    <div className="stop" ref={place}>
      <StopButton
        aria-keyshortcuts="Escape"
        data-underway={isUnderway || undefined}
        onStop={() => stop.current()}
      >
        {de.stop.label}
        <small aria-hidden="true">{isUnderway ? de.stop.underway : de.stop.key}</small>
      </StopButton>
    </div>
  );
}

/** Ob einer der Finger oder der Mauszeiger, um die es geht, auf dieser Fläche liegt. */
function isInside(area: HTMLElement, event: Event): boolean {
  const { left, right, top, bottom } = area.getBoundingClientRect();
  const points =
    'changedTouches' in event
      ? [...(event as TouchEvent).changedTouches]
      : [event as unknown as { clientX: number; clientY: number }];
  return points.some(
    ({ clientX, clientY }) =>
      clientX >= left && clientX < right && clientY >= top && clientY < bottom,
  );
}
