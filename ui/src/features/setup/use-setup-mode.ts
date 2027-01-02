import { useCallback, useEffect, useRef } from 'react';

import type { Axis, StatusData } from '../../api/protocol';
import type { CommandSender, JogDirection } from './use-continuous-jog';

/** Weiter als 1 mm fährt ohne Referenz niemand auf einen Druck. */
export const setupSteps = [0.01, 0.1, 1] as const;
export type SetupStep = (typeof setupSteps)[number];

export interface SetupMode {
  isOn: boolean;
  /** Eine Achse fährt gerade ihren Schritt. */
  isMoving: boolean;
  enter: () => void;
  leave: () => void;
  step: (axis: Axis, direction: JogDirection, distance: SetupStep) => void;
}

/**
 * Der Einrichtbetrieb aus Sicht einer Ansicht (ADR-0041).
 *
 * SAFETY: It ends when its view is left. Otherwise an axis without a reference could still be moved
 * by whoever comes back later and does not remember.
 */
export function useSetupMode(status: StatusData | null, sendCommand: CommandSender): SetupMode {
  const isOn = status?.setup != null;
  const send = useCallback<(...command: Parameters<CommandSender>) => void>(
    (action, params) => void sendCommand(action, params).catch(() => undefined),
    [sendCommand],
  );
  const enter = useCallback(() => send('setup.enter', {}), [send]);
  const leave = useCallback(() => send('setup.leave', {}), [send]);
  const step = useCallback<SetupMode['step']>(
    (axis, direction, distance_mm) => send('setup.step', { axis, direction, distance_mm }),
    [send],
  );

  const latest = useRef({ isOn, leave });
  useEffect(() => {
    latest.current = { isOn, leave };
  });
  useEffect(
    () => () => {
      if (latest.current.isOn) latest.current.leave();
    },
    [],
  );
  return { isOn, isMoving: status?.setup?.moving != null, enter, leave, step };
}
