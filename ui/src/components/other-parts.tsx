import type { AxisRange, OtherPart, ProgramCheck } from '../api/program-check';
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
 * Frühere Teile, von denen der Service glaubt, dass sie noch auf dem Tisch stehen (ADR-0030).
 *
 * SAFETY: He cannot look for himself, and about a part that is still there he warns no more. So every
 * one is named, with its place, for many call each part „1001.nc“. The mark is the harmless side, and
 * it takes a second of holding. What may be the very part this program goes on with is marked from the
 * start. What somebody has marked stays marked: After the next check the same line stood there empty,
 * above a key that says „Keines davon“.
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
            {part.spots.map((spot) => (
              <small key={`${spot.x_mm} ${spot.y_mm}`}>{describePlace(spot, axes)}</small>
            ))}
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

/** Woran dasselbe Teil auch nach der nächsten Prüfung zu erkennen ist. Seine Nummer ist dann neu. */
function nameOf({ program, spots, wcs }: OtherPart): string {
  return JSON.stringify([program, wcs, spots]);
}

function describe({ program, spots, wcs }: OtherPart): string {
  const { milledPart, milledParts, touchedPart, touchedParts } = de.start;
  const [one, several] = program === null ? [touchedPart, touchedParts] : [milledPart, milledParts];
  const values = { program: program ?? '', wcs: wcs.toUpperCase() };
  return interpolate(spots.length === 1 ? one : several, values);
}

/** Sagt, wo es steht: mit Worten, so wie jemand davor es sieht, und mit Zahlen. */
function describePlace(
  { x_mm: x, y_mm: y }: OtherPart['spots'][number],
  axes: ProgramCheck['axes'],
): string {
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
