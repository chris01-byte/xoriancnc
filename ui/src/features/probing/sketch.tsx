import type { ReactNode } from 'react';

import type { Direction, LowestPoint, ProbingKind } from '../../api/protocol';

/** Wohin der Taster sucht. Ohne Angabe zeigt die Skizze eine von mehreren Möglichkeiten. */
export interface Sides {
  axis?: 'x' | 'y';
  direction?: Direction;
  x_direction?: Direction;
  y_direction?: Direction;
  /** Wo ein breites Werkzeug am tiefsten hängt. */
  lowest_point?: LowestPoint;
  /** Dorthin zeigt die Schneide, an der ein breites Werkzeug gemessen wird. */
  tooth_direction?: Direction | undefined;
}

type Point = readonly [x: number, y: number];

const ball = 7;

/**
 * Zeigt, wo der Taster stehen muss und wohin er fährt.
 *
 * Von oben gesehen ist rechts X plus und oben Y plus, so wie man von vorn auf die Maschine sieht. Von
 * der Seite ist oben Z plus. Alle Zeichnungen zählen von der Mitte eines Felds aus 100 × 100.
 */
export function Sketch({ kind, sides = {} }: { kind: ProbingKind; sides?: Sides }) {
  return (
    <svg aria-hidden="true" className="sketch" viewBox="-50 -50 100 100">
      {drawings[kind](sides)}
    </svg>
  );
}

const drawings: Record<ProbingKind, (sides: Sides) => ReactNode> = {
  edge: ({ axis = 'x', direction = 'plus' }) => {
    const sign = signOf(direction);
    // Gezeichnet ist die Suche nach X plus. Alle anderen sind gedreht.
    const at = ([x, y]: Point): Point => (axis === 'x' ? [sign * x, y] : [y, sign * x]);
    return (
      <>
        <Part
          points={[
            [12, -50],
            [50, -50],
            [50, 50],
            [12, 50],
          ].map((point) => at(point as unknown as Point))}
        />
        <Way points={[at([-22, 0]), at([1, 0])]} />
        <Ball at={at([12 - ball, 0])} isGhost />
        <Ball at={at([-30, 0])} />
      </>
    );
  },
  corner_outside: ({ x_direction = 'plus', y_direction = 'plus' }) => {
    const at = mirrored(x_direction, y_direction);
    return (
      <>
        <Part points={[at([-4, -10]), at([50, -10]), at([50, 50]), at([-4, 50])]} />
        <Way isAround points={[at([-32, 6]), at([-32, -36]), at([18, -36]), at([18, -30])]} />
        <Way points={[at([-24, 6]), at([-15, 6])]} />
        <Way points={[at([18, -34]), at([18, -21])]} />
        <Ball at={at([-4 - ball, 6])} isGhost />
        <Ball at={at([18, -10 - ball])} isGhost />
        <Ball at={at([-32, 6])} />
      </>
    );
  },
  corner_inside: ({ x_direction = 'plus', y_direction = 'plus' }) => {
    const at = mirrored(x_direction, y_direction);
    return (
      <>
        <Part
          points={[
            at([20, -50]),
            at([50, -50]),
            at([50, 50]),
            at([-50, 50]),
            at([-50, 20]),
            at([20, 20]),
          ]}
        />
        <Way points={[at([-12, -20]), at([9, -20])]} />
        <Way points={[at([-20, -12]), at([-20, 9])]} />
        <Ball at={at([20 - ball, -20])} isGhost />
        <Ball at={at([-20, 20 - ball])} isGhost />
        <Ball at={at([-20, -20])} />
      </>
    );
  },
  bore: () => (
    <>
      <path className="sketch__part" d={`M-50-50H50V50H-50Z${circle(34)}`} fillRule="evenodd" />
      <FourWays to={24} />
      <Ball at={[0, 0]} />
    </>
  ),
  calibrate_tip: () => (
    <>
      <path className="sketch__part" d={`${circle(46)}${circle(33)}`} fillRule="evenodd" />
      <FourWays to={23} />
      <Ball at={[0, 0]} />
    </>
  ),
  surface: () => (
    <>
      <Part
        points={[
          [-50, -50],
          [50, -50],
          [50, -22],
          [-50, -22],
        ]}
      />
      <Probe />
    </>
  ),
  calibrate_length: () => (
    <>
      <Table />
      <Part
        points={[
          [-18, -42],
          [18, -42],
          [18, -22],
          [-18, -22],
        ]}
      />
      <Probe />
    </>
  ),
  tool_length: (sides) => <OnTheToolsetter {...sides} />,
  calibrate_toolsetter: (sides) => <OnTheToolsetter isChosen {...sides} />,
};

/** Spiegle eine Zeichnung, die für die Suche nach X plus und Y plus gemacht ist. */
function mirrored(x_direction: Direction, y_direction: Direction) {
  const [x_sign, y_sign] = [signOf(x_direction), signOf(y_direction)];
  return ([x, y]: Point): Point => [x_sign * x, y_sign * y];
}

function signOf(direction: Direction): 1 | -1 {
  return direction === 'plus' ? 1 : -1;
}

/** Im Bild zählt Y nach unten, an der Maschine nach hinten. */
function pathOf(points: readonly Point[]): string {
  return `M${points.map(([x, y]) => `${x} ${-y}`).join('L')}`;
}

function circle(radius: number): string {
  return `M${-radius} 0a${radius} ${radius} 0 1 0 ${2 * radius} 0a${radius} ${radius} 0 1 0 ${-2 * radius} 0z`;
}

/** Das Werkstück. Wo es am Rand endet, geht es weiter. */
function Part({ points }: { points: readonly Point[] }) {
  return <path className="sketch__part" d={`${pathOf(points)}Z`} />;
}

/** Die Kugel des Tasters: wo sie anfangs steht, oder wo sie berührt. */
function Ball({ at: [x, y], isGhost = false }: { at: Point; isGhost?: boolean }) {
  return (
    <circle
      className={isGhost ? 'sketch__contact' : 'sketch__probe'}
      cx={x}
      cy={-y}
      r={isGhost ? ball - 1 : ball}
    />
  );
}

/** Eine Suche mit ihrer Richtung, oder der Weg dorthin. */
function Way({ isAround = false, points }: { isAround?: boolean; points: readonly Point[] }) {
  if (isAround) return <path className="sketch__around" d={pathOf(points)} />;
  const [[fromX, fromY], [toX, toY]] = [points[0] as Point, points[points.length - 1] as Point];
  const length = Math.hypot(toX - fromX, toY - fromY);
  const [x, y] = [(toX - fromX) / length, (toY - fromY) / length];
  const back: Point = [toX - 7 * x, toY - 7 * y];
  return (
    <>
      <path className="sketch__way" d={pathOf([[fromX, fromY], back])} />
      <path
        className="sketch__tip"
        d={`${pathOf([
          [toX, toY],
          [back[0] - 4.5 * y, back[1] + 4.5 * x],
          [back[0] + 4.5 * y, back[1] - 4.5 * x],
        ])}Z`}
      />
    </>
  );
}

function FourWays({ to }: { to: number }) {
  const ends: readonly Point[] = [
    [1, 0],
    [-1, 0],
    [0, 1],
    [0, -1],
  ];
  return ends.map(([x, y]) => (
    <Way
      key={`${x} ${y}`}
      points={[
        [x * (ball + 2), y * (ball + 2)],
        [x * to, y * to],
      ]}
    />
  ));
}

/** Von der Seite: der Taster in der Spindel, darunter der Weg hinunter. */
function Probe() {
  return (
    <>
      <Spindle at={0} />
      <path
        className="sketch__stylus"
        d={pathOf([
          [0, 26],
          [0, 12],
        ])}
      />
      <path className="sketch__body" d="M-9-38H9V-26H-9Z" />
      <Way
        points={[
          [0, 0],
          [0, -19],
        ]}
      />
      <Ball at={[0, 8]} />
    </>
  );
}

function Spindle({ at }: { at: number }) {
  return <path className="sketch__spindle" d={`M${at - 14}-50h28v7l-5 5h-18l-5-5z`} />;
}

function Table() {
  return <path className="sketch__table" d="M-50 42H50V50H-50Z" />;
}

/** Von der Seite: das Werkzeug fährt oben hinüber und auf den Messtaster hinunter. */
function OnTheToolsetter({
  isChosen = false,
  lowest_point,
  tooth_direction: tooth,
}: Pick<Sides, 'lowest_point' | 'tooth_direction'> & { isChosen?: boolean }) {
  if (lowest_point === 'center') return <PointedToolOnTheToolsetter isChosen={isChosen} />;
  if (tooth !== undefined) return <WideToolBesideTheToolsetter isChosen={isChosen} tooth={tooth} />;
  return (
    <>
      <Table />
      <path className="sketch__part" d="M14 24H34V42H14Z" />
      <path className={isChosen ? 'sketch__chosen' : 'sketch__plate'} d="M10 18H38V24H10Z" />
      <Spindle at={-24} />
      <path className="sketch__tool" d="M-28-38H-20V-10H-28Z" />
      <Way
        isAround
        points={[
          [-12, 24],
          [24, 24],
          [24, 10],
        ]}
      />
      <Way
        points={[
          [24, 12],
          [24, -14],
        ]}
      />
    </>
  );
}

/** Von der Seite: Ein breites Werkzeug mit einer Spitze steht genau über ihm. */
function PointedToolOnTheToolsetter({ isChosen }: { isChosen: boolean }) {
  return (
    <>
      <Table />
      <path className="sketch__part" d="M-9 24h18v18h-18z" />
      <path className={isChosen ? 'sketch__chosen' : 'sketch__plate'} d="M-12 18h24v6h-24z" />
      <Spindle at={0} />
      <path className="sketch__tool" d="M-26-38H26V-30L0-10L-26-30Z" />
      {/* Die Spitze, auf die es ankommt. */}
      <path className="sketch__probe" d="M-7-15.4H7L0-10Z" />
      <Way
        points={[
          [0, 7],
          [0, -15],
        ]}
      />
    </>
  );
}

/** Von der Seite: Ein breites Werkzeug steht neben ihm, eine Schneide genau über seiner Mitte. */
function WideToolBesideTheToolsetter({ isChosen, tooth }: { isChosen: boolean; tooth: Direction }) {
  const sign = signOf(tooth);
  const setter = sign * 26;
  const plate = isChosen ? 'sketch__chosen' : 'sketch__plate';
  return (
    <>
      <Table />
      <path className="sketch__part" d={`M${setter - 9} 24h18v18h-18z`} />
      <path className={plate} d={`M${setter - 12} 18h24v6h-24z`} />
      <Spindle at={-sign * 6} />
      <path className="sketch__tool" d={`M${-sign * 6 - 6}-38h12v10h-12z`} />
      <path className="sketch__tool" d={`M${-sign * 6 - 32}-28h64v12h-64z`} />
      {/* Die Schneide, auf die es ankommt. */}
      <path className="sketch__probe" d={`M${setter - 4}-16h8v7h-8z`} />
      <Way
        points={[
          [setter, 5],
          [setter, -15],
        ]}
      />
    </>
  );
}
