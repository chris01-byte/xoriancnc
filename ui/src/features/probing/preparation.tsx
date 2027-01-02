import { useState } from 'react';

import type {
  Direction,
  Feeler,
  LowestPoint,
  ProbingKind,
  StatusData,
  ToolEntry,
} from '../../api/protocol';
import { Choice } from '../../components/choice';
import { NumberField } from '../../components/number-field';
import { Signal } from '../../components/signal';
import { TouchButton } from '../../components/touch-button';
import { de, interpolate } from '../../i18n/de';
import { formatMillimetres } from '../../i18n/format';
import { useSettled, useUnsurprised } from '../../state/press-guard';
import { useStandingStill } from '../../state/use-standing-still';
import { referenceText } from '../tools/reference-text';
import { feelerOf, whyNot } from './obstacle';
import { orderOf, type Order, type OrderForm, type WideTool } from './order';
import { Sketch, type Sides } from './sketch';

interface PreparationProps {
  form: OrderForm;
  /** Er ist unterwegs, oder noch steht nicht im Status, was er bewirkt. */
  isUnderway: boolean;
  kind: ProbingKind;
  onBack: () => void;
  onForm: (form: OrderForm) => void;
  onStart: (order: Extract<Order, { params: unknown }>) => void;
  /** Warum der letzte Versuch nicht ging oder was inzwischen anders ist. */
  problem: string | null;
  status: StatusData | null;
  tools: readonly ToolEntry[];
}

/**
 * Zeigt, wo der Taster stehen muss, fragt, was der Service nicht wissen kann, und startet.
 *
 * SAFETY: Where it goes is never chosen beforehand. And below there is always just one sentence: what
 * is still missing, or that the axes are about to move.
 */
export function Preparation({
  form,
  isUnderway,
  kind,
  onBack,
  onForm,
  onStart,
  problem,
  status,
  tools,
}: PreparationProps) {
  const feeler = feelerOf(kind);
  const number = status?.tool?.number ?? 0;
  const tool = tools.find((entry) => entry.tool === number);
  const { onWide, wide } = useWideTool(status, feeler, tool);
  const order = orderOf(kind, form, number, wide);
  const why = whyNot(status, kind);
  const isProven = status?.probing?.[feeler]?.proven === true;
  const place = usePlace(status, feeler);
  const isSettled = useSettled(JSON.stringify([kind, form, wide]));
  // Das ändert nie er selbst, solange der Dialog offen ist.
  const isExpected = useUnsurprised(JSON.stringify([place.text, number]));
  const canStart =
    why === null && isProven && 'params' in order && !isUnderway && isSettled && isExpected;
  return (
    <>
      <Description
        form={form}
        isWide={wide !== null}
        kind={kind}
        onForm={onForm}
        status={status}
        tool={tool}
      />
      {wide === null ? null : (
        <LowestPointChoice kind={kind} onWide={onWide} tool={number} wide={wide} />
      )}
      <FeelerSignal name={feeler} status={status} />
      <div className="dialog__actions dialog__actions--told">
        <NextStep
          feeler={feeler}
          hasMoved={place.hasMoved}
          isProven={isProven}
          order={order}
          why={why ?? problem}
        />
        <TouchButton onClick={onBack}>{de.probing.back}</TouchButton>
        <TouchButton
          disabled={!canStart}
          onClick={() => {
            if ('params' in order) onStart(order);
          }}
          tone="primary"
        >
          {startText(kind, number)}
        </TouchButton>
      </div>
    </>
  );
}

/** SAFETY: The key names the tool. Whoever has another one in his hand sees it there at last. */
function startText(kind: ProbingKind, tool: number): string {
  if (feelerOf(kind) === 'probe') return de.probing.start;
  if (tool === 0) return de.probing.startMeasuring;
  return interpolate(kind === 'tool_length' ? de.probing.measureTool : de.probing.setUpWith, {
    tool,
  });
}

/** Was er zu einem breiten Werkzeug schon gesagt hat. Für ein anderes gilt es nicht. */
function useWideTool(status: StatusData | null, feeler: Feeler, tool: ToolEntry | undefined) {
  const [said, setSaid] = useState<Pick<WideTool, 'isToothThere' | 'lowestPoint'> & { of: number }>(
    { isToothThere: false, lowestPoint: undefined, of: 0 },
  );
  const setter = status?.probing?.toolsetter;
  const isWide =
    feeler === 'toolsetter' &&
    tool !== undefined &&
    setter != null &&
    tool.diameter_mm > setter.plate_diameter_mm;
  // SAFETY: Whoever puts in another cutter turns its spindle anew. The tick stayed and let T2 go.
  const { isToothThere, lowestPoint } =
    said.of === tool?.tool ? said : { isToothThere: false, lowestPoint: undefined };
  return {
    onWide: (next: Partial<WideTool>) =>
      setSaid({ isToothThere, lowestPoint, ...next, of: tool?.tool ?? 0 }),
    wide: isWide ? { isToothThere, lowestPoint, tooth: setter.tooth_direction } : null,
  };
}

/**
 * Fragt bei einem Werkzeug, das breiter ist als die Tastfläche, wo es am tiefsten hängt.
 *
 * SAFETY: Neither of the two is chosen beforehand. With the wrong one it comes out too short, and
 * every program goes too deep by that much.
 */
function LowestPointChoice({
  kind,
  onWide,
  tool,
  wide,
}: {
  kind: ProbingKind;
  onWide: (next: Partial<WideTool>) => void;
  tool: number;
  wide: WideTool;
}) {
  const options = {
    center: { lowest_point: 'center' },
    edge: { tooth_direction: wide.tooth },
  } as const satisfies Record<LowestPoint, Sides>;
  return (
    <>
      <Choice
        className="choice--sketches"
        label={interpolate(de.probing.lowest.question, { tool })}
        onChoose={(lowestPoint: LowestPoint) => onWide({ isToothThere: false, lowestPoint })}
        options={(['center', 'edge'] as const).map((point) => [
          point,
          <SketchKey key={point} kind={kind} sides={options[point]}>
            {de.probing.lowest[point]}
          </SketchKey>,
        ])}
        showsLabel
        value={wide.lowestPoint}
      />
      {wide.lowestPoint === 'edge' ? (
        <fieldset className="note" data-tone="danger">
          <p>{de.probing.turnTooth[wide.tooth]}</p>
          <label className="check">
            <input
              checked={wide.isToothThere}
              onChange={() => onWide({ isToothThere: !wide.isToothThere })}
              type="checkbox"
            />
            <span>{de.probing.toothIsThere}</span>
          </label>
        </fieldset>
      ) : null}
    </>
  );
}

/** Was er dazu wissen und angeben muss, mit der Skizze daneben oder auf den Tasten. */
function Description({
  form,
  isWide,
  kind,
  onForm,
  status,
  tool,
}: Pick<PreparationProps, 'form' | 'kind' | 'onForm' | 'status'> & {
  isWide: boolean;
  tool: ToolEntry | undefined;
}) {
  const probing = status?.probing;
  const reference =
    kind === 'calibrate_length'
      ? status?.length_reference
      : kind === 'tool_length'
        ? probing?.toolsetter?.reference
        : null;
  const text = (
    <div className="probing__text">
      <p>
        {interpolate(de.probing.how[kind], {
          furthest: formatMillimetres(probing?.probe?.max_search_distance_mm ?? 0),
        })}
      </p>
      {tool === undefined || feelerOf(kind) === 'probe' ? null : (
        // SAFETY: It measures what is in according to the control, not what is chosen in the table.
        // He had put in T2 and not named it, and T1 got its length.
        <p>
          <strong>
            {interpolate(
              kind === 'tool_length' ? de.probing.measuredTool : de.probing.knownLength,
              {
                length: formatMillimetres(tool.length_mm),
                tool: tool.tool,
                type: de.tools.types[tool.type],
              },
            )}
          </strong>
        </p>
      )}
      {reference == null ? null : (
        <p>{interpolate(de.probing.reference, { reference: referenceText(reference) })}</p>
      )}
      {kind === 'calibrate_tip' ? (
        <NumberField
          label={de.probing.ring}
          onChange={(ring) => onForm({ ...form, ring })}
          value={form.ring}
        />
      ) : null}
    </div>
  );
  const choose = (sides: Sides) => onForm({ ...form, sides });
  if (kind === 'edge') {
    return (
      <>
        {text}
        <SideChoice onChoose={choose} sides={form.sides} />
      </>
    );
  }
  if (kind === 'corner_inside' || kind === 'corner_outside') {
    return (
      <>
        {text}
        <CornerChoice kind={kind} onChoose={choose} sides={form.sides} />
        {kind === 'corner_outside' ? (
          <NumberField
            label={de.probing.distance[form.sides.y_direction ?? 'unknown']}
            onChange={(distance) => onForm({ ...form, distance })}
            value={form.distance}
          />
        ) : null}
      </>
    );
  }
  // Ein breites Werkzeug zeigen gleich darunter die Tasten.
  return isWide ? (
    text
  ) : (
    <div className="probing__description">
      <Sketch kind={kind} />
      {text}
    </div>
  );
}

const sidesOfEdge = {
  left: { axis: 'x', direction: 'minus' },
  right: { axis: 'x', direction: 'plus' },
  front: { axis: 'y', direction: 'minus' },
  back: { axis: 'y', direction: 'plus' },
} as const satisfies Record<keyof typeof de.probing.sides, Sides>;
type Side = keyof typeof sidesOfEdge;

/** Auf welcher Seite vom Taster das Teil liegt. Dorthin fährt er. */
function SideChoice({ onChoose, sides }: { onChoose: (sides: Sides) => void; sides: Sides }) {
  const names = Object.keys(sidesOfEdge) as Side[];
  return (
    <Choice
      className="choice--sketches"
      label={de.probing.side}
      onChoose={(side: Side) => onChoose(sidesOfEdge[side])}
      options={names.map((side) => [
        side,
        <SketchKey key={side} kind="edge" sides={sidesOfEdge[side]}>
          {de.probing.sides[side]}
        </SketchKey>,
      ])}
      showsLabel
      value={names.find(
        (side) =>
          sidesOfEdge[side].axis === sides.axis && sidesOfEdge[side].direction === sides.direction,
      )}
    />
  );
}

const corners = [
  ['left', 'back'],
  ['right', 'back'],
  ['left', 'front'],
  ['right', 'front'],
] as const;

/**
 * Welche Ecke es ist.
 *
 * SAFETY: An outer corner lies the other way round than an inner one: At the front left corner of a
 * part the probe goes to the right, in the front left corner of a pocket to the left.
 */
function CornerChoice({
  kind,
  onChoose,
  sides,
}: {
  kind: 'corner_inside' | 'corner_outside';
  onChoose: (sides: Sides) => void;
  sides: Sides;
}) {
  const [towardsLow, towardsHigh]: readonly [Direction, Direction] =
    kind === 'corner_outside' ? ['plus', 'minus'] : ['minus', 'plus'];
  const sidesOf = ([x, y]: (typeof corners)[number]) => ({
    x_direction: x === 'left' ? towardsLow : towardsHigh,
    y_direction: y === 'front' ? towardsLow : towardsHigh,
  });
  return (
    <Choice
      className="choice--sketches"
      label={de.probing.corner[kind]}
      onChoose={(index: number) => {
        const corner = corners[index];
        if (corner !== undefined) onChoose(sidesOf(corner));
      }}
      options={corners.map((corner, index) => [
        index,
        <SketchKey key={index} kind={kind} sides={sidesOf(corner)}>
          {de.probing.corners[corner[0]][corner[1]]}
        </SketchKey>,
      ])}
      showsLabel
      value={corners.findIndex((corner) => {
        const { x_direction, y_direction } = sidesOf(corner);
        return x_direction === sides.x_direction && y_direction === sides.y_direction;
      })}
    />
  );
}

/** Eine Taste mit ihrer Skizze darauf. */
export function SketchKey({
  children,
  kind,
  sides,
}: {
  children: string;
  kind: ProbingKind;
  sides?: Sides;
}) {
  return (
    <span className="sketch-key">
      <Sketch kind={kind} sides={sides} />
      {children}
    </span>
  );
}

/** Was er gerade meldet. Wer ihn antippt, sieht hier, dass es ankommt. */
function FeelerSignal({ name, status }: { name: Feeler; status: StatusData | null }) {
  const tripped = status?.probing?.[name]?.tripped ?? null;
  return (
    <dl className="signals">
      <Signal
        label={de.probing.signal[name]}
        state={tripped === null ? 'unknown' : tripped ? 'notable' : 'normal'}
      >
        {tripped === null
          ? de.common.unknown
          : tripped
            ? de.diagnostics.triggered
            : de.diagnostics.free}
      </Signal>
    </dl>
  );
}

/**
 * Was noch fehlt, warum es eben nicht ging, oder was gleich geschieht.
 *
 * SAFETY: It stays right above the keys, however low the screen is. Otherwise somebody starts without
 * having read that the axes are about to move.
 */
function NextStep({
  feeler,
  hasMoved,
  isProven,
  order,
  why,
}: {
  feeler: Feeler;
  hasMoved: boolean;
  isProven: boolean;
  order: Order;
  why: string | null;
}) {
  // SAFETY: A plug that is out looks like a probe that touches nothing. First somebody taps it.
  const [text, tone] =
    why !== null
      ? [why, 'danger']
      : !isProven
        ? [de.probing.prove[feeler], 'action']
        : 'missing' in order
          ? [order.missing, 'action']
          : [hasMoved ? de.probing.moved : de.probing.warning, 'caution'];
  return (
    <p className="note" data-tone={tone} role="status">
      {text}
    </p>
  );
}

/**
 * Wo die Achsen stehen, und ob sie verfahren sind, seit er hier hinsieht.
 *
 * SAFETY: The search begins there. For the tool setter it does not matter, Z goes up first.
 */
function usePlace(status: StatusData | null, feeler: Feeler) {
  const at = status?.position?.machine;
  const x = useStandingStill(at?.x);
  const y = useStandingStill(at?.y);
  const z = useStandingStill(at?.z);
  return {
    hasMoved: feeler === 'probe' && (x.hasMoved || y.hasMoved || z.hasMoved),
    text: `${x.at} ${y.at} ${z.at}`,
  };
}
