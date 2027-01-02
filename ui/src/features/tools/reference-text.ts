import type { LengthReference } from '../../api/protocol';
import { de, interpolate } from '../../i18n/de';
import { formatMoment } from '../../i18n/format';

/** Womit und wann die Bezugshöhe gesetzt ist. */
export function referenceText({ set_at, tool }: LengthReference): string {
  const how = tool === 0 ? de.tools.withEmpty : de.tools.withTool;
  return interpolate(how, { moment: formatMoment(set_at), tool });
}
