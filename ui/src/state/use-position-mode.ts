import { useState } from 'react';

import { axes, type Position } from '../api/protocol';

/** Was die Istwerte zählen: vom Nullpunkt aus, von der Maschine aus oder ab der gemerkten Stelle. */
export type PositionMode = 'work' | 'machine' | 'measured';

/** Diese Strecke will jemand sehen. `isThere`: Der Status nennt ihre Stelle schon. */
interface Distance {
  from: Position;
  isThere: boolean;
}

/**
 * Was die Istwerte zeigen, und wie man es wählt. `measuredFrom` ist die Stelle, von der aus der
 * Service gerade eine Strecke misst, `undefined`, solange das nicht zu lesen ist.
 *
 * SAFETY: There is only one such place. After somebody else had begun anew the distance jumped to 0
 * without a word, and one that ended with a stop came back by itself. So it ends for good as soon as
 * another place counts, and then the workpiece does (B-305, B-315).
 */
export function usePositionMode(measuredFrom: Position | null | undefined) {
  const [chosen, setChosen] = useState<'work' | 'machine' | Distance>('work');
  if (typeof chosen !== 'string' && measuredFrom !== undefined) {
    const isThere = isSamePlace(chosen.from, measuredFrom);
    // Die Antwort auf „Strecke messen“ kommt oft vor dem Status.
    if (isThere && !chosen.isThere) setChosen({ ...chosen, isThere });
    if (!isThere && chosen.isThere) setChosen('work');
  }
  const mode: PositionMode =
    typeof chosen === 'string' ? chosen : chosen.isThere ? 'measured' : 'work';
  return {
    mode,
    choose(next: PositionMode) {
      if (next !== 'measured') setChosen(next);
      else if (measuredFrom != null) setChosen({ from: measuredFrom, isThere: true });
    },
    /** Von hier aus misst der Service jetzt. */
    measureFrom: (from: Position) => setChosen({ from, isThere: false }),
  };
}

function isSamePlace(one: Position, other: Position | null): boolean {
  return other !== null && axes.every((axis) => one[axis] === other[axis]);
}
