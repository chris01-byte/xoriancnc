import type {
  CommandParams,
  Direction,
  LowestPoint,
  ProbingKind,
  ProbingState,
} from '../../api/protocol';
import { de } from '../../i18n/de';
import { parseNumber } from '../../i18n/format';
import type { Sides } from './sketch';

/** Was der Bediener zu einem Ablauf angibt. Vorgegeben ist nie, wohin es geht. */
export interface OrderForm {
  distance: string;
  ring: string;
  sides: Sides;
}

export const emptyForm: OrderForm = { distance: '10', ring: '', sides: {} };

/** Die Angaben zu einem Kommando, oder was noch fehlt. */
export type Order = { params: CommandParams } | { missing: string };

/** Was er zu einem Werkzeug sagt, das breiter ist als die Tastfläche. */
export interface WideTool {
  isToothThere: boolean;
  lowestPoint: LowestPoint | undefined;
  /** Dorthin muss die Schneide zeigen, an der gemessen wird. */
  tooth: Direction;
}

/**
 * Macht aus den Eingaben ein Kommando. Die Grenzen stehen im Vertrag. `wide` ist `null`, wenn der
 * Messtaster das Werkzeug überall berührt.
 *
 * SAFETY: A face mill is hollow in the middle, a drill has its tip there. Measured in the wrong
 * place either one comes out too short, and every program goes too deep by that much (B-366).
 */
export function orderOf(
  kind: ProbingKind,
  form: OrderForm,
  tool: number,
  wide: WideTool | null,
): Order {
  const { why } = de.probing;
  const { axis, direction, x_direction, y_direction } = form.sides;
  switch (kind) {
    case 'edge':
      return axis === undefined || direction === undefined
        ? { missing: why.choose }
        : { params: { axis, direction } };
    case 'corner_inside':
    case 'corner_outside': {
      if (x_direction === undefined || y_direction === undefined) {
        return { missing: why.chooseCorner[kind] };
      }
      const corner = { x_direction, y_direction };
      if (kind === 'corner_inside') return { params: corner };
      const distance_mm = parseNumber(form.distance);
      return distance_mm >= 2 && distance_mm <= 100
        ? { params: { ...corner, distance_mm } }
        : { missing: why.noDistance };
    }
    case 'calibrate_tip': {
      const diameter_mm = parseNumber(form.ring);
      return diameter_mm >= 5 && diameter_mm <= 200
        ? { params: { diameter_mm } }
        : { missing: why.noRing };
    }
    case 'tool_length':
    case 'calibrate_toolsetter':
      if (wide === null) return { params: { tool } };
      if (wide.lowestPoint === undefined) return { missing: why.chooseLowest };
      if (wide.lowestPoint === 'edge' && !wide.isToothThere) {
        return { missing: why.turnTooth[wide.tooth] };
      }
      return { params: { tool, lowest_point: wide.lowestPoint } };
    default:
      return { params: {} };
  }
}

/**
 * Wohin der laufende Ablauf sucht, so wie der Status es nennt.
 *
 * SAFETY: `null` when it has a direction and nobody knows which. Then there is no sketch: Started in
 * another window or before a reload, it always showed an arrow to the right.
 */
export function sidesWhile(kind: ProbingKind, { x, y }: ProbingState['directions']): Sides | null {
  switch (kind) {
    case 'edge':
      if (x !== undefined) return { axis: 'x', direction: x };
      return y === undefined ? null : { axis: 'y', direction: y };
    case 'corner_inside':
    case 'corner_outside':
      return x === undefined || y === undefined ? null : { x_direction: x, y_direction: y };
    default:
      return { tooth_direction: x };
  }
}
