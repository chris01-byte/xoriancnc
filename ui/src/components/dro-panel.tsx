import { useState } from 'react';

import type { DroMode, Position, StatusData } from '../api/protocol';
import { axes } from '../api/protocol';
import { de } from '../i18n/de';
import { TouchButton } from './touch-button';

interface DroPanelProps {
  status: StatusData | null;
}

const droModes: readonly DroMode[] = ['machine', 'work', 'dtg'];

/** Zeigt die vom Service gelieferten Maschinen-, Werkstück- oder Restwegwerte. */
export function DroPanel({ status }: DroPanelProps) {
  const [mode, setMode] = useState<DroMode>('machine');
  const position = status?.position?.[mode] ?? null;

  return (
    <section aria-label={de.dro.title} className="dro-panel">
      <div className="section-heading">
        <h1>{de.dro.title}</h1>
        <div aria-label={de.dro.title} className="segmented-control">
          {droModes.map((droMode) => (
            <TouchButton
              aria-pressed={mode === droMode}
              className="segmented-control__button"
              key={droMode}
              onClick={() => setMode(droMode)}
            >
              {de.dro[droMode]}
            </TouchButton>
          ))}
        </div>
      </div>
      <div className="dro-values">
        {axes.map((axis) => (
          <div className="dro-value" key={axis}>
            <span>{de.axis[axis]}</span>
            <output>{formatPosition(position, axis)}</output>
            <small>{de.dro.unit}</small>
          </div>
        ))}
      </div>
    </section>
  );
}

function formatPosition(position: Position | null, axis: keyof Position): string {
  return position === null ? de.common.unknown : position[axis].toFixed(3);
}
