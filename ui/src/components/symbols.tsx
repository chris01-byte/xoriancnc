import type { MachineKind } from '../state/machine-view';

/** Ein Zeichen als Fläche in einem Feld von 24 × 24. */
const shapes = {
  bar: 'M12 1 20 5l3 7-3 7-8 4-8-4-3-7 3-7zM5 10v4h14v-4z',
  power: 'M10.4 1h3.2v11h-3.2zM6.3 4.4l2 2.6a7 7 0 1 0 7.4 0l2-2.6a10.2 10.2 0 1 1-11.4 0z',
  check: 'M2.5 12.8 5.4 9.9l4.3 4.3 9-9 2.8 2.9L9.7 19.9z',
  play: 'M5 2l17 10L5 22z',
  rehearsal: 'M5 2l17 10L5 22zM7.8 6.9v10.2L16.5 12z',
  pause: 'M4 3h6v18H4zM14 3h6v18h-6z',
  tool: 'M9 1h6v8h-1v5l-2 9-2-9V9H9zM2 6h4v2H2zM18 6h4v2h-4z',
  cross:
    'M12 1l4 5h-2.5v4.5H18V8l5 4-5 4v-2.5h-4.5V18H16l-4 5-4-5h2.5v-4.5H6V16l-5-4 5-4v2.5h4.5V6H8z',
  arrow: 'M2 10h11V4.5L23 12l-10 7.5V14H2z',
  step: 'M1 10h9V4.5L19 12l-9 7.5V14H1zM20 3h3v18h-3z',
  warning: 'M12 1.5 23.5 22H.5zM10.7 8.5v7h2.6v-7zM10.7 17.2v2.5h2.6v-2.5z',
  link: 'M13 1 4 13.5h6L8.5 23 20 9.5h-7z',
  probe:
    'M8.5 1h7v6h-7zM11 7h2v5h-2zM12 11.5a3.6 3.6 0 1 0 0 7.2 3.6 3.6 0 0 0 0-7.2zM2 20.5h20V23H2z',
  dots: 'M2 9.5h5v5H2zM9.5 9.5h5v5h-5zM17 9.5h5v5h-5z',
  key: 'M8 6a6 6 0 1 0 5.7 8H16v3h3v-3h4v-4h-9.3A6 6 0 0 0 8 6zm0 4a2 2 0 1 1 0 4 2 2 0 0 1 0-4z',
} as const;

export type ShapeName = keyof typeof shapes;

/** Zeichnet ein Zeichen in der Farbe der Schrift. Es wiederholt nur, was daneben steht. */
export function Shape({ name }: { name: ShapeName }) {
  return (
    <svg aria-hidden="true" className="shape" viewBox="0 0 24 24">
      <path d={shapes[name]} fillRule="evenodd" />
    </svg>
  );
}

/** Das Zeichen für einen Referenzpunkt, wie es auf Maschinenzeichnungen steht. */
export function ReferenceMark({ isHomed }: { isHomed: boolean }) {
  return (
    <svg aria-hidden="true" className="shape" viewBox="0 0 24 24">
      <path d="M12 1a11 11 0 1 0 0 22 11 11 0 0 0 0-22zm0 2.5a8.5 8.5 0 1 1 0 17 8.5 8.5 0 0 1 0-17z" />
      {isHomed ? <path d="M12 12V2a10 10 0 0 1 10 10zM12 12v10A10 10 0 0 1 2 12z" /> : null}
    </svg>
  );
}

const machineShapes: Partial<Record<MachineKind, ShapeName>> = {
  login: 'key',
  connecting: 'dots',
  lost: 'link',
  unreadable: 'warning',
  unknown_reference: 'warning',
  failed: 'warning',
  estop: 'bar',
  starting: 'dots',
  off: 'power',
  tool_change: 'tool',
  probing: 'probe',
  jogging: 'cross',
  setup: 'step',
  program_paused: 'pause',
  program: 'play',
  dry_run: 'rehearsal',
  moving: 'arrow',
  idle: 'check',
};

/** Das Zeichen zu dem, was die Maschine tut. */
export function MachineSymbol({ kind }: { kind: MachineKind }) {
  const name = machineShapes[kind];
  return name === undefined ? <ReferenceMark isHomed={kind === 'homing'} /> : <Shape name={name} />;
}
