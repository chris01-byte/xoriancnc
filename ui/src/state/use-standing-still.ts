import { useState } from 'react';

/** Weniger ist nur Zittern der Anzeige. */
const movedMm = 0.02;

/**
 * Wo eine Achse steht, und ob sie verfahren ist, seit dieser Dialog offen ist.
 *
 * SAFETY: „Hier“ is where the axis stands when the button is pressed. Another window can drive it
 * away meanwhile, and nothing in this one said so (B-304, B-312). `at` is `undefined` while the place
 * is not to be read.
 */
export function useStandingStill(at: number | undefined) {
  const [here, setHere] = useState({ at, hasMoved: false });
  if (at !== undefined && here.at === undefined) setHere({ at, hasMoved: false });
  else if (at !== undefined && here.at !== undefined && Math.abs(at - here.at) > movedMm) {
    setHere({ at, hasMoved: true });
  }
  return here;
}
