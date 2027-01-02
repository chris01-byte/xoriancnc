import type { AxisRange, OtherPart, ProgramCheck, Range } from '../api/program-check';
import { de, interpolate } from '../i18n/de';
import { HoldButton } from './hold-button';

interface OtherPartsProps {
  /** Wie weit die Achsen fahren, so weit reicht der Tisch. */
  axes: ProgramCheck['axes'];
  isDisabled: boolean;
  /** Die mit diesen Nummern stehen nicht mehr auf dem Tisch. */
  onGone: (numbers: readonly number[]) => void;
  onMark: (marks: Marks) => void;
  /** Gehören dem Dialog: Nach der nächsten Prüfung sind sie noch da. */
  marks: Marks;
  parts: readonly OtherPart[];
}

/** Zu welchem Teil der Bediener selbst gesagt hat, ob es noch dasteht. */
export type Marks = ReadonlyMap<string, boolean>;

/**
 * Bereiche auf dem Tisch, in denen der Service noch ein früheres Teil vermutet (ADR-0030).
 *
 * SAFETY: He cannot look for himself, and where he has forgotten a part he warns no more. So he asks
 * about the place and not about the program: It may have milled a whole row, and only the middle one
 * is gone, or the part of another program stands right beside. The mark is the harmless side, and it
 * takes a second of holding. Where this program mills as well, it is marked from the start. What
 * somebody has marked stays marked: After the next check the same line stood there empty, above a key
 * that says that nothing is there.
 */
export function OtherParts({ axes, isDisabled, marks, onGone, onMark, parts }: OtherPartsProps) {
  const isStillThere = (part: OtherPart) => marks.get(nameOf(part)) ?? part.may_be_own;
  const gone = parts.filter((part) => !isStillThere(part));
  const isMarked = gone.length < parts.length;
  return (
    <fieldset className="note other-parts" data-tone="caution">
      <legend>{de.start.otherParts}</legend>
      <p>{de.start.otherPartsHint}</p>
      {parts.map((part) => (
        <label key={part.number}>
          <input
            checked={isStillThere(part)}
            onChange={() => onMark(new Map([...marks, [nameOf(part), !isStillThere(part)]]))}
            type="checkbox"
          />
          <span>
            {describe(part)}
            <small>{describePlace(part, axes)}</small>
            {part.may_be_own ? <small>{de.start.mayBeOwn}</small> : null}
          </span>
        </label>
      ))}
      <HoldButton
        className="other-parts__gone"
        disabled={isDisabled || gone.length === 0}
        onHeld={() => onGone(gone.map(({ number }) => number))}
      >
        {isMarked ? de.start.othersGone : de.start.allGone}
      </HoldButton>
    </fieldset>
  );
}

/** Woran derselbe Bereich auch nach der nächsten Prüfung zu erkennen ist. Seine Nummer ist dann neu. */
function nameOf({ program, region, wcs }: OtherPart): string {
  return JSON.stringify([program, wcs, region]);
}

/** Nennt den Bereich in Zahlen, auf ganze Millimeter nach außen gerundet. */
function describe({ region }: OtherPart): string {
  const between = ({ max_mm, min_mm }: Range) =>
    interpolate(de.start.between, { from: Math.floor(min_mm), to: Math.ceil(max_mm) });
  return interpolate(de.start.stillThere, { x: between(region.x), y: between(region.y) });
}

/** Sagt mit Worten, wo das ist, so wie jemand davor es sieht, und was dort zuletzt geschah. */
function describePlace({ program, region, wcs }: OtherPart, axes: ProgramCheck['axes']): string {
  const { back, front, left, right } = de.probing.sides;
  const words =
    axes === null
      ? []
      : [along(region.y, axes.y, front, back), along(region.x, axes.x, left, right)];
  const side = words.filter((word) => word !== null).join(' ') || de.start.inTheMiddle;
  const told = program === null ? de.start.lastZeroed : de.start.lastMilled;
  return interpolate(told, { program: program ?? '', side, wcs: wcs.toUpperCase() });
}

/** In welchem Drittel des Verfahrwegs er liegt. `null`: Im mittleren. Ein langer reicht hinüber. */
function along(
  { max_mm, min_mm }: Range,
  { travel_max_mm, travel_min_mm }: AxisRange,
  low: string,
  high: string,
): string | null {
  const travel = travel_max_mm - travel_min_mm;
  if (max_mm - min_mm > travel / 2) return interpolate(de.start.across, { from: low, to: high });
  const share = ((min_mm + max_mm) / 2 - travel_min_mm) / travel;
  if (share < 1 / 3) return low;
  return share > 2 / 3 ? high : null;
}
