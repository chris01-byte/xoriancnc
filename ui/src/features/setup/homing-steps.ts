import { axes, type Axis, type StatusFields } from '../../api/protocol';
import { de, interpolate } from '../../i18n/de';

export type HomingTarget = Axis | 'all';
export const homingTargets: readonly HomingTarget[] = ['all', ...axes];

/**
 * Nennt in der Reihenfolge der Referenzfahrt, welche Achsen wohin fahren. Gleiche Nummern im Profil
 * fahren zusammen.
 */
export function homingSteps(setup: StatusFields['axes'], target: HomingTarget): readonly string[] {
  const moving = target === 'all' ? axes : [target];
  const sequences = [...new Set(moving.map((axis) => setup[axis].homing.sequence))];
  return sequences
    .sort((one, other) => one - other)
    .map((sequence) => {
      const together = moving.filter((axis) => setup[axis].homing.sequence === sequence);
      const parts = together.map((axis) => {
        const { direction } = setup[axis].homing;
        // Bei Z weiß jeder, was oben ist. Bei X und Y zählt die Richtung der Achse.
        const where = axis === 'z' ? de.homing.vertical[direction] : de.homing.flat[direction];
        return interpolate(where, { axis: de.axis[axis] });
      });
      return parts.join(', ');
    });
}
