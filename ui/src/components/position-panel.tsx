import { axes, type Axis, type Position, type StatusData } from '../api/protocol';
import { de, interpolate } from '../i18n/de';
import { formatPosition } from '../i18n/format';
import { Choice } from './choice';
import { Pane } from './pane';
import { ReferenceMark } from './symbols';

const plainModes = ['work', 'machine'] as const;

/** Was die Istwerte zählen: vom Nullpunkt aus, von der Maschine aus oder ab dieser Stelle. */
export type PositionMode = 'work' | 'machine' | { from: Position };

interface PositionPanelProps {
  chosen: PositionMode;
  onChoose: (mode: PositionMode) => void;
  status: StatusData | null;
}

/** Istwerte in jeder Ansicht, mit dem Restweg darunter und dem Zeichen für „referenziert“. */
export function PositionPanel({ chosen, onChoose, status }: PositionPanelProps) {
  const from = status?.position?.measured_from ?? null;
  // SAFETY: There is only one such place. After somebody else has begun anew the distance jumped to 0
  // without a word, and one that ended with a stop came back by itself. Then the workpiece counts.
  const mode =
    typeof chosen === 'string' ? chosen : isSamePlace(chosen.from, from) ? 'measured' : 'work';
  const modes = from === null ? plainModes : [...plainModes, 'measured' as const];
  const position = status?.position?.[mode] ?? null;
  const rest = status?.position?.dtg ?? null;
  const wcs = status?.active_wcs?.toUpperCase() ?? de.common.unknown;
  // Sie bleibt nach einem „Stopp“ stehen und gilt für alles, was danach kommt.
  const isShifted = mode === 'work' && status?.position?.shifted === true;
  // SAFETY: Whoever wants to try something without danger has to see whether a real machine moves.
  // They had named the simulator at the start, and the last profile was in force (B-263).
  const isSimulated = status?.link?.hostmot2 === 'sim';

  return (
    <Pane
      aside={
        // SAFETY: Nobody may take a distance for a position on the workpiece.
        mode === 'measured' ? (
          <mark data-tone="action">{de.dro.distanceOnly}</mark>
        ) : isShifted ? (
          <mark>{de.dro.shifted}</mark>
        ) : (
          <span>{de.dro.unit}</span>
        )
      }
      className="positions"
      label={de.dro.title}
      title={isSimulated ? de.dro.simulated : de.dro.title}
    >
      <Choice
        label={de.dro.system}
        onChoose={(name) =>
          onChoose(name === 'measured' ? (from === null ? 'work' : { from }) : name)
        }
        options={modes.map((name) => [name, interpolate(de.dro.modes[name], { wcs })])}
        value={mode}
      />
      {axes.map((axis) => (
        <div className="position" key={axis}>
          <span className="position__axis">{de.axis[axis]}</span>
          <HomedMark homed={status?.homed} axis={axis} />
          <output aria-label={interpolate(de.dro.value, { axis: de.axis[axis] })}>
            {textOf(position, axis)}
          </output>
          <small>
            {de.dro.dtg} {textOf(rest, axis)}
          </small>
        </div>
      ))}
    </Pane>
  );
}

function isSamePlace(one: Position, other: Position | null): boolean {
  return other !== null && axes.every((axis) => one[axis] === other[axis]);
}

function HomedMark({ axis, homed }: { axis: Axis; homed: StatusData['homed'] }) {
  if (homed === undefined) return <span />;
  const isHomed = homed[axis];
  return (
    <span
      className="position__homed"
      data-homed={isHomed}
      title={isHomed ? de.dro.homed : de.dro.notHomed}
    >
      <ReferenceMark isHomed={isHomed} />
    </span>
  );
}

function textOf(position: Position | null, axis: Axis): string {
  return position === null ? de.common.unknown : formatPosition(position[axis]);
}
