import { useState } from 'react';

import type { Axis, Direction } from '../../api/protocol';
import { Choice } from '../../components/choice';
import { TouchButton } from '../../components/touch-button';
import { de, interpolate } from '../../i18n/de';
import { stepText } from '../setup/jog-choices';
import { setupSteps, type SetupMode, type SetupStep } from '../setup/use-setup-mode';

interface AxisStepsProps {
  axis: Axis;
  canEnter: boolean;
  canStep: boolean;
  mode: SetupMode;
}

const directions: readonly Direction[] = ['minus', 'plus'];

/**
 * Die beiden Tasten der Achse, um die es gerade geht, mit dem Schalter für den Einrichtbetrieb.
 *
 * SAFETY: They are always here, grey while they do nothing, and never under something that grows.
 * Whoever presses twice must not hit an answer, and not an axis either.
 *
 * SAFETY: A tenth of a millimetre is hard to see, and whoever sees nothing presses again and again.
 * A whole one can be seen, and it is still the smallest harm if she goes the wrong way.
 */
export function AxisSteps({ axis, canEnter, canStep, mode }: AxisStepsProps) {
  const [step, setStep] = useState<SetupStep>(1);
  return (
    <section aria-label={de.setup.setupMode} className="axis-steps">
      <div>
        <TouchButton
          aria-pressed={mode.isOn}
          disabled={!mode.isOn && !canEnter}
          onClick={mode.isOn ? mode.leave : mode.enter}
        >
          {de.setup.setupMode}
        </TouchButton>
        <Choice
          label={de.setup.step}
          onChoose={setStep}
          options={setupSteps.map((value) => [value, stepText(value)])}
          value={step}
        />
      </div>
      {directions.map((direction) => (
        <TouchButton
          aria-label={`${interpolate(de.setup.jog[direction], { axis: de.axis[axis] })}, ${stepText(step)}`}
          className="jog-key"
          disabled={!canStep || mode.isMoving}
          key={direction}
          onClick={() => mode.step(axis, direction, step)}
        >
          <span>{interpolate(de.setup.jogShort[direction], { axis: de.axis[axis] })}</span>
          <small>{stepText(step)}</small>
        </TouchButton>
      ))}
    </section>
  );
}
