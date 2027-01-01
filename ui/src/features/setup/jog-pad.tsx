import { axes, type Axis } from '../../api/protocol';
import { TouchButton } from '../../components/touch-button';
import { de, interpolate } from '../../i18n/de';
import { stepText, type JogStep } from './jog-choices';
import type { ContinuousJogController, JogDirection } from './use-continuous-jog';

interface JogPadProps {
  /** Ob diese Achse gerade fahren darf. Eine, die fährt, bleibt bedienbar. */
  canMove: (axis: Axis) => boolean;
  /** Fehlt im Einrichtbetrieb. Dort fährt nie etwas, solange jemand hält. */
  jog?: ContinuousJogController;
  onStep: (axis: Axis, direction: JogDirection) => void;
  step: JogStep;
  /** `null`, wenn die Grenze der Achse nicht zu lesen ist. */
  velocity?: (axis: Axis) => number | null;
}

const fixed = () => 0;

const directions: readonly JogDirection[] = ['plus', 'minus'];

/**
 * Tastenkreuz für X und Y, daneben Z. Oben ist plus, wie an der Maschine.
 *
 * SAFETY: Every key says what a press on it does, a step or a run for as long as it is held. There
 * used to be two sets of the same six keys, one above the other.
 */
export function JogPad({ canMove, jog, onStep, step, velocity = fixed }: JogPadProps) {
  return (
    <div className="jog-pad">
      {axes.flatMap((axis) =>
        directions.map((direction) => {
          const speed = velocity(axis);
          const isDisabled = !jog?.isActive(axis) && (speed === null || !canMove(axis));
          const handlers =
            speed === null
              ? {}
              : step === null
                ? jog?.pointerHandlers(axis, direction, speed)
                : { onClick: () => onStep(axis, direction) };
          const label = interpolate(de.setup.jog[direction], { axis: de.axis[axis] });
          return (
            <TouchButton
              aria-label={`${label}, ${stepText(step)}`}
              className="jog-key"
              data-place={`${axis}-${direction}`}
              disabled={isDisabled}
              key={`${axis}-${direction}`}
              {...handlers}
            >
              <span>{interpolate(de.setup.jogShort[direction], { axis: de.axis[axis] })}</span>
              <small>{stepText(step)}</small>
            </TouchButton>
          );
        }),
      )}
      <p className="jog-pad__middle" aria-hidden="true">
        <strong>{stepText(step)}</strong>
        {step === null ? de.setup.whileHeld : de.setup.perPress}
      </p>
    </div>
  );
}
