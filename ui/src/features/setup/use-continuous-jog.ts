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
  onPointerDown: PointerEventHandler<HTMLButtonElement>;
  onPointerLeave: PointerEventHandler<HTMLButtonElement>;
}

export interface ContinuousJogController {
  isActive: (axis: Axis) => boolean;
  /** Ob gerade irgendeine Achse so fährt. */
  isAnyActive: boolean;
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
  const heldPointers = useRef(new Map<number, Axis>());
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

    // SAFETY: Letting go stops the axis, whatever has become of the key under the finger by now. In
    // the trial it had turned into „1 mm“ and no longer knew of any release.
    const letGo = ({ buttons, pointerId, type }: PointerEvent) => {
      const axis = heldPointers.current.get(pointerId);
      // SAFETY: While another mouse button is held, letting go of this one reports only a move.
      if (axis === undefined || (type === 'pointermove' && (buttons & primaryButton) !== 0)) return;
      heldPointers.current.delete(pointerId);
      stop(axis);
    };
    const endings = ['pointerup', 'pointercancel', 'pointermove'] as const;

    for (const name of endings) window.addEventListener(name, letGo, true);
    window.addEventListener('blur', stopAll);
    window.addEventListener('pagehide', stopAll);
    window.addEventListener('contextmenu', stopBeforeMenu, true);
    document.addEventListener('visibilitychange', stopWhenHidden);
    return () => {
      for (const name of endings) window.removeEventListener(name, letGo, true);
      window.removeEventListener('contextmenu', stopBeforeMenu, true);
      window.removeEventListener('blur', stopAll);
      window.removeEventListener('pagehide', stopAll);
      document.removeEventListener('visibilitychange', stopWhenHidden);
      // SAFETY: Component teardown must not leave a browser-owned jog renewal alive.
      stopAll();
    };
  }, [stop, stopAll]);

  const pointerHandlers = useCallback(
    (axis: Axis, direction: JogDirection, velocityMmMin: number): JogPointerHandlers => ({
      onPointerDown: (event) => {
        if (event.button !== 0) {
          return;
        }
        if (typeof event.currentTarget.setPointerCapture === 'function') {
          event.currentTarget.setPointerCapture(event.pointerId);
        }
        heldPointers.current.set(event.pointerId, axis);
        start(axis, direction, velocityMmMin);
      },
      onPointerLeave: () => stop(axis),
      onLostPointerCapture: () => stop(axis),
    }),
    [start, stop],
  );

  return {
    isActive: (axis) => activeAxes.has(axis),
    isAnyActive: activeAxes.size > 0,
    pointerHandlers,
    start,
    stop,
  };
}
