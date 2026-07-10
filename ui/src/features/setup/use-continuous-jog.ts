import { useCallback, useEffect, useRef, useState } from 'react';
import type { PointerEventHandler } from 'react';

import type { Axis, CommandAction, CommandParams, CommandResponse } from '../../api/protocol';

export type JogDirection = 'plus' | 'minus';

export type CommandSender = (
  action: CommandAction,
  params: CommandParams,
) => Promise<CommandResponse>;

interface ActiveJog {
  timer: ReturnType<typeof setInterval> | null;
}

export interface JogPointerHandlers {
  onLostPointerCapture: PointerEventHandler<HTMLButtonElement>;
  onPointerCancel: PointerEventHandler<HTMLButtonElement>;
  onPointerDown: PointerEventHandler<HTMLButtonElement>;
  onPointerLeave: PointerEventHandler<HTMLButtonElement>;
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

/**
 * Ergänzt die Service-Totmann-Sicherung um einen lokalen Halte- und Stop-Pfad.
 * Ein aktiver Jog wird in kurzen Abständen erneuert, aber nie nach einem
 * Verbindungswechsel automatisch wieder aufgenommen.
 */
export function useContinuousJog(
  sendCommand: CommandSender,
  renewalIntervalMs = 250,
): ContinuousJogController {
  const activeJogs = useRef(new Map<Axis, ActiveJog>());
  const [activeAxes, setActiveAxes] = useState<ReadonlySet<Axis>>(() => new Set());

  const publishActiveAxes = useCallback(() => {
    setActiveAxes(new Set(activeJogs.current.keys()));
  }, []);

  const stop = useCallback(
    (axis: Axis) => {
      const activeJog = activeJogs.current.get(axis);
      if (activeJog === undefined) {
        return;
      }
      activeJogs.current.delete(axis);
      if (activeJog.timer !== null) {
        clearInterval(activeJog.timer);
      }
      publishActiveAxes();
      // SAFETY: Clear renewal before the stop command so no later tick can prolong this jog.
      void sendCommand('jog.stop', { axis }).catch(() => undefined);
    },
    [publishActiveAxes, sendCommand],
  );

  const start = useCallback(
    (axis: Axis, direction: JogDirection, velocityMmMin: number) => {
      if (activeJogs.current.has(axis)) {
        return;
      }

      const params = { axis, direction, velocity_mm_min: velocityMmMin };
      activeJogs.current.set(axis, { timer: null });
      publishActiveAxes();

      const renew = () => {
        void sendCommand('jog.start', params)
          .then((response) => {
            if (response.status === 'rejected') {
              stop(axis);
            }
          })
          .catch(() => stop(axis));
      };
      renew();
      const activeJog = activeJogs.current.get(axis);
      if (activeJog !== undefined) {
        activeJog.timer = setInterval(renew, renewalIntervalMs);
      }
    },
    [publishActiveAxes, renewalIntervalMs, sendCommand, stop],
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

    window.addEventListener('blur', stopAll);
    window.addEventListener('pagehide', stopAll);
    document.addEventListener('visibilitychange', stopWhenHidden);
    return () => {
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
          start(axis, direction, velocityMmMin);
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
