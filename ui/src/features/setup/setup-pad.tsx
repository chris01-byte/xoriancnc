import { useId, useState } from 'react';

import { axes, type StatusData } from '../../api/protocol';
import { Choice } from '../../components/choice';
import { de } from '../../i18n/de';
import { formatPosition } from '../../i18n/format';
import { stepText } from './jog-choices';
import { JogPad } from './jog-pad';
import { setupSteps, type SetupMode, type SetupStep } from './use-setup-mode';

interface SetupPadProps {
  canStep: boolean;
  mode: SetupMode;
  status: StatusData | null;
}

/**
 * Das Tastenkreuz im Einrichtbetrieb: ein Druck, ein Schritt.
 *
 * SAFETY: While a step is under way the keys are grey. The service refuses the next one anyway, and
 * nothing is ever remembered.
 */
export function SetupPad({ canStep, mode, status }: SetupPadProps) {
  const [step, setStep] = useState<SetupStep>(0.1);
  const moved = status?.setup?.moved_mm;
  const movedId = useId();
  return (
    <>
      <JogPad
        canMove={() => canStep && !mode.isMoving}
        onStep={(axis, direction) => mode.step(axis, direction, step)}
        step={step}
      />
      <div className="jog__choices">
        <Choice
          className="choice--square"
          label={de.setup.step}
          onChoose={setStep}
          options={setupSteps.map((value) => [value, stepText(value)])}
          showsLabel
          value={step}
        />
        <p className="hint">{de.setup.setupSpeed}</p>
        <div>
          <p className="jog__legend" id={movedId}>
            {de.setup.moved}
          </p>
          <dl className="jog__moved" aria-labelledby={movedId}>
            {axes.map((axis) => (
              <div key={axis}>
                <dt>{de.axis[axis]}</dt>
                <dd>{moved === undefined ? de.common.unknown : formatPosition(moved[axis])}</dd>
              </div>
            ))}
          </dl>
        </div>
      </div>
    </>
  );
}
