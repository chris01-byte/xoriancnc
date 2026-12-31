import type { CommandParams, ProbingKind } from '../../api/protocol';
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

/** Macht aus den Eingaben ein Kommando. Die Grenzen stehen im Vertrag. */
export function orderOf(kind: ProbingKind, form: OrderForm, tool: number): Order {
  const { why } = de.probing;
  const { axis, direction, x_direction, y_direction } = form.sides;
  switch (kind) {
    case 'edge':
      return axis === undefined || direction === undefined
        ? { missing: why.choose }
        : { params: { axis, direction } };
    case 'corner_inside':
    case 'corner_outside': {
      if (x_direction === undefined || y_direction === undefined) return { missing: why.choose };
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
      return { params: { tool } };
    default:
      return { params: {} };
  }
}
