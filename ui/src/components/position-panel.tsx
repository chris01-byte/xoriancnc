import { axes, type Axis, type Position, type StatusData } from '../api/protocol';
import { de, interpolate } from '../i18n/de';
import { formatPosition } from '../i18n/format';
import type { PositionMode } from '../state/use-position-mode';
import { Choice } from './choice';
import { Pane } from './pane';
import { ReferenceMark } from './symbols';

const plainModes = ['work', 'machine'] as const;

interface PositionPanelProps {
  mode: PositionMode;
  onChoose: (mode: PositionMode) => void;
  status: StatusData | null;
}

/** Istwerte in jeder Ansicht, mit dem Restweg darunter und dem Zeichen für „referenziert“. */
export function PositionPanel({ mode, onChoose, status }: PositionPanelProps) {
  const isMeasuring = status?.position?.measured_from != null;
  const modes =
    isMeasuring || mode === 'measured' ? [...plainModes, 'measured' as const] : plainModes;
  const position = status?.position?.[mode] ?? null;
  const rest = status?.position?.dtg ?? null;
  const wcs = status?.active_wcs?.toUpperCase() ?? de.common.unknown;
  // Sie bleibt nach einem „Stopp“ stehen und gilt für alles, was danach kommt.
  const isShifted = mode === 'work' && status?.position?.shifted === true;
  const doubt = mode === 'work' ? (status?.position?.z_doubt ?? null) : null;
  const lock = status?.z_lock ?? null;
  // SAFETY: Whoever wants to try something without danger has to see whether a real machine moves.
  // They had named the simulator at the start, and the last profile was in force (B-263).
  const isSimulated = status?.link?.hostmot2 === 'sim';
  const isTold = doubt !== null || isShifted || lock !== null;

  return (
    <Pane
      aside={
        // SAFETY: Nobody may take a distance for a position on the workpiece.
        mode === 'measured' ? (
          <mark data-tone="action">{de.dro.distanceOnly}</mark>
        ) : lock !== null ? (
          // SAFETY: The program says -60 and she stands at the very top. Nobody may rely on it.
          <mark>{de.dro.zCalculated}</mark>
        ) : doubt !== null ? (
          // SAFETY: Z said 5, and the tip stood 4 mm in the part. In MDI nobody asks about that.
          <mark>{interpolate(de.dro.zDoubt, { tool: doubt.tool })}</mark>
        ) : isShifted ? (
          <mark>{de.dro.shifted}</mark>
        ) : (
          <span>{de.dro.unit}</span>
        )
      }
      className="positions"
      label={de.dro.title}
      title={!isSimulated ? de.dro.title : isTold ? de.dro.simulatedShort : de.dro.simulated}
    >
      <Choice
        label={de.dro.system}
        onChoose={onChoose}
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
            {axis === 'z' && lock !== null ? (
              <mark>{interpolate(de.dro.zHeld, { z: formatPosition(lock.machine_mm) })}</mark>
            ) : (
              `${de.dro.dtg} ${textOf(rest, axis)}`
            )}
          </small>
        </div>
      ))}
    </Pane>
  );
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
