import { useState } from 'react';

import type { OtherPart } from '../api/program-check';
import { de, interpolate } from '../i18n/de';
import { HoldButton } from './hold-button';

interface OtherPartsProps {
  isDisabled: boolean;
  /** Diese stehen nicht mehr auf dem Tisch. */
  onGone: (parts: readonly OtherPart[]) => void;
  parts: readonly OtherPart[];
}

/**
 * Frühere Teile, von denen der Service glaubt, dass sie noch auf dem Tisch stehen (ADR-0030).
 *
 * SAFETY: He cannot look for himself, and about a part that is still there he warns no more. So every
 * one is named, nothing is chosen beforehand, the mark is the harmless side, and it takes a second of
 * holding. „Tisch ist leer“ would be wrong here, for the part of this program stands on it.
 */
export function OtherParts({ isDisabled, onGone, parts }: OtherPartsProps) {
  const [stillThere, setStillThere] = useState<ReadonlySet<OtherPart>>(new Set());
  const gone = parts.filter((part) => !stillThere.has(part));
  return (
    <fieldset className="note" data-tone="caution">
      <legend>{de.start.otherParts}</legend>
      <p>{de.start.otherPartsHint}</p>
      {parts.map((part) => (
        <label key={`${part.wcs} ${part.program}`}>
          <input
            checked={stillThere.has(part)}
            onChange={() => {
              const next = new Set(stillThere);
              if (!next.delete(part)) next.add(part);
              setStillThere(next);
            }}
            type="checkbox"
          />
          <span>
            {interpolate(part.program === null ? de.start.touchedPart : de.start.milledPart, {
              program: part.program ?? '',
              wcs: part.wcs.toUpperCase(),
            })}
          </span>
        </label>
      ))}
      <HoldButton
        className="other-parts__gone"
        disabled={isDisabled || gone.length === 0}
        onHeld={() => onGone(gone)}
      >
        {stillThere.size === 0 ? de.start.allGone : de.start.othersGone}
      </HoldButton>
    </fieldset>
  );
}
