import { axes, type Axis, type StatusFields } from '../../api/protocol';
import { de, interpolate } from '../../i18n/de';

export type HomingTarget = Axis | 'all';
export const homingTargets: readonly HomingTarget[] = ['all', ...axes];

/** Die Achsen, um die es geht. */
export function homingAxes(target: HomingTarget): readonly Axis[] {
  return target === 'all' ? axes : [target];
}

/** Welche davon laut Status schon auf ihrem Referenzschalter stehen. */
export function axesOnSwitch(io: StatusFields['io'], target: HomingTarget): readonly Axis[] {
  return homingAxes(target).filter((axis) => io.limits[axis].home === true);
}

/** Welche davon keinen Referenzschalter haben. Sie gelten als referenziert, wo sie gerade stehen. */
export function axesByHand(setup: StatusFields['axes'], target: HomingTarget): readonly Axis[] {
  return homingAxes(target).filter((axis) => setup[axis].homing.method === 'manual');
}

/**
 * Nennt in der Reihenfolge der Referenzfahrt, welche Achsen wohin fahren. Gleiche Nummern im Profil
 * fahren zusammen.
 *
 * SAFETY: An axis whose switch is already tripped first drives away from it, the other way round.
 * The question used to promise „Z nach oben“, and Z went down.
 */
export function homingSteps(
  setup: StatusFields['axes'],
  target: HomingTarget,
  onSwitch: readonly Axis[],
): readonly string[] {
  const moving = homingAxes(target);
  const sequences = [...new Set(moving.map((axis) => setup[axis].homing.sequence))];
  return sequences
    .sort((one, other) => one - other)
    .map((sequence) => {
      const together = moving.filter((axis) => setup[axis].homing.sequence === sequence);
      const parts = together.map((axis) => {
        const { direction } = setup[axis].homing;
        if (direction === null) {
          return interpolate(de.homing.byHand, { axis: de.axis[axis] });
        }
        const texts = onSwitch.includes(axis) ? de.homing.awayFirst : de.homing.straight;
        // Bei Z weiß jeder, was oben ist. Bei X und Y zählt die Richtung der Achse.
        const where = texts[axis === 'z' ? 'vertical' : 'flat'][direction];
        return interpolate(where, { axis: de.axis[axis] });
      });
      return parts.join(', ');
    });
}
