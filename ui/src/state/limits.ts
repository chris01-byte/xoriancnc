import { axes, type Axis, type StatusFields } from '../api/protocol';

export interface AxisOnLimit {
  axis: Axis;
  /**
   * Die Richtungen, in die sie vielleicht wegfahren kann.
   *
   * SAFETY: Both, if the two switches of the axis hang on one input. Then nobody but the operator
   * knows at which end she stands.
   */
  ways: readonly ('minus' | 'plus')[];
}

/** Nennt die Achsen, die laut Status einen ausgelösten Endschalter haben. */
export function axesOnLimit(io: StatusFields['io'] | undefined): readonly AxisOnLimit[] {
  return axes.flatMap((axis): readonly AxisOnLimit[] => {
    const { max, min } = io?.limits[axis] ?? {};
    if (min !== true && max !== true) return [];
    return [{ axis, ways: min && max ? ['minus', 'plus'] : min ? ['plus'] : ['minus'] }];
  });
}
