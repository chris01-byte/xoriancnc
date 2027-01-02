import { useState } from 'react';

import { wcsValues, type StatusFields, type Wcs } from '../../api/protocol';
import { de } from '../../i18n/de';

/** `undefined`, solange sie sich nicht lesen lassen. Dann weiß niemand, welches gemeint ist. */
type Origins = StatusFields['origins'] | undefined;

/**
 * In welches Koordinatensystem ein neuer Nullpunkt kommt.
 *
 * SAFETY: After every program G54 counts. Whoever zeroed for the part in G55 and forgot to choose it
 * moved G54, and nobody could tell (B-176). So with several in use there is a question every time,
 * and none of them is chosen beforehand.
 */
export function useSystemChoice(origins: Origins) {
  const inUse = origins?.systems ?? [];
  // SAFETY: Whatever was there once stays there to be chosen. With an empty G55 chosen, another window
  // went back to G54, and the dialog did too: The next press moved the zero point of the other part.
  const [offered, setOffered] = useState<readonly Wcs[]>([]);
  const missing = inUse.filter(({ wcs }) => !offered.includes(wcs));
  if (missing.length > 0) setOffered([...offered, ...missing.map(({ wcs }) => wcs)]);
  const systems = wcsValues.filter((wcs) => offered.includes(wcs));
  const [chosen, choose] = useState<Wcs>();
  const only = systems.length === 1 ? systems[0] : chosen;
  return {
    choose,
    chosen,
    inUse,
    /** Warum es noch keines gibt. */
    missing: origins === undefined ? de.setup.zeroUnknown : de.setup.zeroChoose,
    systems,
    // Sind sie nicht zu lesen, benutzt vielleicht schon jemand ein zweites.
    wcs: origins === undefined ? undefined : only,
  };
}
