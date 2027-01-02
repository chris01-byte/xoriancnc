import type { Axis, Direction } from '../../api/protocol';
import { de, interpolate } from '../../i18n/de';

/**
 * Die Maschine von oben, bei Z von vorn, mit dem Pfeil, in dessen Richtung das Werkzeug gewandert
 * sein muss. Der Pfeil gehört zum letzten Schritt und nicht immer zu Plus.
 */
export function DirectionSketch({ axis, direction }: { axis: Axis; direction: Direction }) {
  const label = interpolate(de.setup.jog[direction], { axis: de.axis[axis] });
  const isUp = axis === 'z';
  // Nach rechts gezeichnet und dann gedreht: Y plus zeigt nach hinten, also auf dem Bild nach oben.
  const turns = { x: 0, y: -90, z: -90 }[axis] + (direction === 'plus' ? 0 : 180);
  return (
    <svg aria-label={label} className="direction-sketch" role="img" viewBox="0 0 240 180">
      {isUp ? (
        <>
          <rect className="direction-sketch__table" height="18" width="180" x="30" y="146" />
          <rect className="direction-sketch__part" height="26" width="84" x="78" y="120" />
        </>
      ) : (
        <>
          <rect className="direction-sketch__table" height="140" width="200" x="20" y="20" />
          <rect className="direction-sketch__part" height="60" width="90" x="75" y="60" />
        </>
      )}
      <circle className="direction-sketch__tool" cx="120" cy="90" r="11" />
      <g transform={`translate(120 90) rotate(${turns})`}>
        <path className="direction-sketch__arrow" d="M18 -6 H58 V-17 L84 0 L58 17 V6 H18 Z" />
      </g>
    </svg>
  );
}
