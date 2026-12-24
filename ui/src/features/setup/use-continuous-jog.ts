import { useCallback, useEffect, useRef, useState } from 'react';
import type { PointerEventHandler } from 'react';

import type { Axis, CommandAction, CommandParams, CommandResponse } from '../../api/protocol';

export type JogDirection = 'plus' | 'minus';

export type CommandSender = (
  action: CommandAction,
  params: CommandParams,
) => Promise<CommandResponse>;

export interface JogPointerHandlers {
  onLostPointerCapture: PointerEventHandler<HTMLButtonElement>;
  onPointerCancel: PointerEventHandler<HTMLButtonElement>;
  onPointerDown: PointerEventHandler<HTMLButtonElement>;
  onPointerLeave: PointerEventHandler<HTMLButtonElement>;
  onPointerMove: PointerEventHandler<HTMLButtonElement>;
  onPointerUp: PointerEventHandler<HTMLButtonElement>;
}

export interface ContinuousJogController {
  isActive: (axis: Axis) => boolean;
  pointerHandlers: (
    axis: Axis,
    direction: JogDirection,
    velocityMmMin: number,
  ) => JogPointerHandlers;
  start: (axis: Axis, direction: JogDirection, velocityMmMin: number) => void;
  stop: (axis: Axis) => void;
}

// Die Frist im Maschinenprozess beträgt 0,5 s. Zwei Erneuerungen dürfen also ausbleiben.
const renewalIntervalMs = 150;
const primaryButton = 1;

/**
 * Bedienseite des Totmanns: Solange der Knopf gehalten wird, erneuert die Oberfläche den Jog.
 * Schweigt sie, hält der Maschinenprozess die Achse an. Danach fährt nichts weiter, bis jemand
 * neu drückt.
 */
export function useContinuousJog(sendCommand: CommandSender): ContinuousJogController {
  const activeJogs = useRef(new Map<Axis, ReturnType<typeof setInterval>>());
  const heldPointers = useRef(new Map<Axis, number>());
  const [activeAxes, setActiveAxes] = useState<ReadonlySet<Axis>>(() => new Set());

  const publishActiveAxes = useCallback(() => {
    setActiveAxes(new Set(activeJogs.current.keys()));
  }, []);

  /** Beende die Erneuerung. Meldet, ob die Achse bis eben gejoggt hat. */
  const release = useCallback(
    (axis: Axis): boolean => {
      const timer = activeJogs.current.get(axis);
      if (timer === undefined) {
        return false;
      }
      activeJogs.current.delete(axis);
      clearInterval(timer);
      publishActiveAxes();
      return true;
    },
    [publishActiveAxes],
  );

  const stop = useCallback(
    (axis: Axis) => {
      // SAFETY: Clear renewal before the stop command so no later tick can prolong this jog.
      if (release(axis)) {
        void sendCommand('jog.stop', { axis }).catch(() => undefined);
      }
    },
    [release, sendCommand],
  );

  const start = useCallback(
    (axis: Axis, direction: JogDirection, velocityMmMin: number) => {
      if (activeJogs.current.has(axis)) {
        return;
      }

      const send = (action: 'jog.start' | 'jog.renew', params: CommandParams) => {
        void sendCommand(action, params)
          .then((response) => {
            if (response.status !== 'rejected') {
              return;
            }
            if (response.reason === 'jog_ended') {
              // Die Achse steht schon. SAFETY: Only a new press may start her again.
              release(axis);
            } else {
              stop(axis);
            }
          })
          .catch(() => stop(axis));
      };
      const timer = setInterval(() => send('jog.renew', { axis }), renewalIntervalMs);
      activeJogs.current.set(axis, timer);
      publishActiveAxes();
      send('jog.start', { axis, direction, velocity_mm_min: velocityMmMin });
    },
    [publishActiveAxes, release, sendCommand, stop],
  );

  const stopAll = useCallback(() => {
    for (const axis of Array.from(activeJogs.current.keys())) {
      stop(axis);
    }
  }, [stop]);

  useEffect(() => {
    const stopWhenHidden = () => {
      if (document.visibilityState === 'hidden') {
        stopAll();
      }
    };

    // SAFETY: An open context menu swallows the release of the button or key. The axis would go on
    // to the end of its travel with nothing pressed.
    const stopBeforeMenu = (event: MouseEvent) => {
      if (activeJogs.current.size === 0) {
        return;
      }
      event.preventDefault();
      // Langes Halten auf dem Touchscreen meldet dasselbe Ereignis, und dort ist es gewollt.
      if ((event as Partial<PointerEvent>).pointerType !== 'touch') {
        stopAll();
      }
    };

    window.addEventListener('blur', stopAll);
    window.addEventListener('pagehide', stopAll);
    window.addEventListener('contextmenu', stopBeforeMenu, true);
    document.addEventListener('visibilitychange', stopWhenHidden);
    return () => {
      window.removeEventListener('contextmenu', stopBeforeMenu, true);
      window.removeEventListener('blur', stopAll);
      window.removeEventListener('pagehide', stopAll);
      document.removeEventListener('visibilitychange', stopWhenHidden);
      // SAFETY: Component teardown must not leave a browser-owned jog renewal alive.
      stopAll();
    };
  }, [stopAll]);

  const pointerHandlers = useCallback(
    (axis: Axis, direction: JogDirection, velocityMmMin: number): JogPointerHandlers => {
      const stopFromPointer: PointerEventHandler<HTMLButtonElement> = (event) => {
        if (
          typeof event.currentTarget.hasPointerCapture === 'function' &&
          event.currentTarget.hasPointerCapture(event.pointerId)
        ) {
          event.currentTarget.releasePointerCapture(event.pointerId);
        }
        heldPointers.current.delete(axis);
        stop(axis);
      };

      return {
        onPointerDown: (event) => {
          if (event.button !== 0) {
            return;
          }
          if (typeof event.currentTarget.setPointerCapture === 'function') {
            event.currentTarget.setPointerCapture(event.pointerId);
          }
          heldPointers.current.set(axis, event.pointerId);
          start(axis, direction, velocityMmMin);
        },
        onPointerMove: (event) => {
          // SAFETY: While another mouse button is held, letting go of this one reports only a move.
          const held = heldPointers.current.get(axis) === event.pointerId;
          if (held && (event.buttons & primaryButton) === 0) {
            stopFromPointer(event);
          }
        },
        onPointerUp: stopFromPointer,
        onPointerCancel: stopFromPointer,
        onPointerLeave: stopFromPointer,
        onLostPointerCapture: () => stop(axis),
      };
    },
    [start, stop],
  );

  return {
    isActive: (axis) => activeAxes.has(axis),
    pointerHandlers,
    start,
    stop,
  };
}
