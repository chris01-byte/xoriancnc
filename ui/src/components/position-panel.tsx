import { useState } from 'react';

import { axes, type Axis, type Position, type StatusData } from '../api/protocol';
import { de, interpolate } from '../i18n/de';
import { Pane } from './pane';
import { ReferenceMark } from './symbols';
import { TouchButton } from './touch-button';

const modes = ['work', 'machine'] as const;

/** Istwerte in jeder Ansicht, mit dem Restweg darunter und dem Zeichen für „referenziert“. */
export function PositionPanel({ status }: { status: StatusData | null }) {
  const [mode, setMode] = useState<(typeof modes)[number]>('work');
  const position = status?.position?.[mode] ?? null;
  const rest = status?.position?.dtg ?? null;
  const wcs = status?.active_wcs?.toUpperCase() ?? de.common.unknown;

  return (
    <Pane aside={<span>{de.dro.unit}</span>} className="positions" title={de.dro.title}>
      <div aria-label={de.dro.system} className="choice" role="group">
        {modes.map((name) => (
          <TouchButton aria-pressed={mode === name} key={name} onClick={() => setMode(name)}>
            {name === 'work' ? interpolate(de.dro.work, { wcs }) : de.dro.machine}
          </TouchButton>
        ))}
      </div>
      {axes.map((axis) => (
        <div className="position" key={axis}>
          <span className="position__axis">{de.axis[axis]}</span>
          <HomedMark homed={status?.homed} axis={axis} />
          <output aria-label={interpolate(de.dro.value, { axis: de.axis[axis] })}>
            {formatPosition(position, axis)}
          </output>
          <small>
            {de.dro.dtg} {formatPosition(rest, axis)}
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

function formatPosition(position: Position | null, axis: Axis): string {
  return position === null ? de.common.unknown : position[axis].toFixed(3);
}
