import { useState } from 'react';

import type { AxisRange, OtherPart, ProgramCheck } from '../api/program-check';
import { de, interpolate } from '../i18n/de';
import { HoldButton } from './hold-button';

interface OtherPartsProps {
  /** Wie weit die Achsen fahren, so weit reicht der Tisch. */
  axes: ProgramCheck['axes'];
  isDisabled: boolean;
  /** Die mit diesen Nummern stehen nicht mehr auf dem Tisch. */
  onGone: (numbers: readonly number[]) => void;
  parts: readonly OtherPart[];
}

/**
 * Frühere Teile, von denen der Service glaubt, dass sie noch auf dem Tisch stehen (ADR-0030).
 *
 * SAFETY: He cannot look for himself, and about a part that is still there he warns no more. So every
 * one is named, with its place, for many call each part „1001.nc“. Nothing is chosen beforehand, the
 * mark is the harmless side, and it takes a second of holding. „Tisch ist leer“ would be wrong here,
 * for the part of this program stands on it.
 */
export function OtherParts({ axes, isDisabled, onGone, parts }: OtherPartsProps) {
  const [stillThere, setStillThere] = useState<ReadonlySet<number>>(new Set());
  const gone = parts.map(({ number }) => number).filter((number) => !stillThere.has(number));
  return (
    <fieldset className="note other-parts" data-tone="caution">
      <legend>{de.start.otherParts}</legend>
      <p>{de.start.otherPartsHint}</p>
      {parts.map((part) => (
        <label key={part.number}>
          <input
            checked={stillThere.has(part.number)}
            onChange={() => {
              const next = new Set(stillThere);
              if (!next.delete(part.number)) next.add(part.number);
              setStillThere(next);
            }}
            type="checkbox"
          />
          <span>
            {interpolate(part.program === null ? de.start.touchedPart : de.start.milledPart, {
              program: part.program ?? '',
              wcs: part.wcs.toUpperCase(),
            })}
            <small>{describePlace(part, axes)}</small>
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

/** Sagt, wo es steht: mit Worten, so wie jemand davor es sieht, und mit Zahlen. */
function describePlace({ x_mm: x, y_mm: y }: OtherPart, axes: ProgramCheck['axes']): string {
  const { back, front, left, right } = de.probing.sides;
  const words = axes === null ? [] : [endOf(y, axes.y, front, back), endOf(x, axes.x, left, right)];
  const side = words.filter((word) => word !== null).join(' ') || de.start.inTheMiddle;
  return interpolate(de.start.partPlace, { side, x: Math.round(x), y: Math.round(y) });
}

/** Das Ende des Verfahrwegs, in dessen Drittel es steht. `null`: In keinem davon. */
function endOf(
  place: number,
  { travel_max_mm: max, travel_min_mm: min }: AxisRange,
  low: string,
  high: string,
): string | null {
  const share = (place - min) / (max - min);
  if (share < 1 / 3) return low;
  return share > 2 / 3 ? high : null;
}
