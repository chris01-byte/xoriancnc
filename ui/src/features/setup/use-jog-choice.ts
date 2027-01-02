import { useMemo, useState } from 'react';

import type { StatusData } from '../../api/protocol';
import { jogSpeeds, type JogSpeed, type JogStep } from './jog-choices';

export interface JogChoice {
  speed: JogSpeed;
  step: JogStep;
  setSpeed: (speed: JogSpeed) => void;
  setStep: (step: JogStep) => void;
}

const slowest = jogSpeeds[0]!;

/**
 * Schrittweite und Geschwindigkeit beim Joggen. Sie bleiben beim Wechsel der Ansicht stehen.
 *
 * SAFETY: Each time the machine is switched on, the speed is back at the slowest. The next one at the
 * machine does not know what somebody chose before (B-45).
 */
export function useJogChoice(status: StatusData | null): JogChoice {
  const [step, setStep] = useState<JogStep>(0.1);
  const [speed, setSpeed] = useState<JogSpeed>(slowest);
  const isOn = status?.machine_state === 'on';
  const [wasOn, setWasOn] = useState(isOn);
  if (isOn !== wasOn) {
    setWasOn(isOn);
    setSpeed(slowest);
  }
  return useMemo(() => ({ speed, step, setSpeed, setStep }), [speed, step]);
}
