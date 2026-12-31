import { useState } from 'react';

import type { Direction, ProbingKind, StatusData, ToolEntry } from '../../api/protocol';
import { Choice } from '../../components/choice';
import { NumberField } from '../../components/number-field';
import { Signal } from '../../components/signal';
import { TouchButton } from '../../components/touch-button';
import { de, interpolate } from '../../i18n/de';
import { formatMillimetres } from '../../i18n/format';
import { useSettled } from '../../state/press-guard';
import { useStandingStill } from '../../state/use-standing-still';
import { referenceText } from '../tools/reference-text';
import { feelerOf, whyNot, type Feeler } from './obstacle';
import { orderOf, type Order, type OrderForm } from './order';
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
  const [isToothThere, setToothThere] = useState(false);
  const feeler = feelerOf(kind);
  const number = status?.tool?.number ?? 0;
  const tool = tools.find((entry) => entry.tool === number);
  const isWide =
    feeler === 'toolsetter' &&
    tool !== undefined &&
    tool.diameter_mm > (status?.probing?.toolsetter?.plate_diameter_mm ?? Infinity);
  const order = orderOf(kind, form, number);
  const why = whyNot(status, kind);
  const isProven = status?.probing?.[feeler]?.proven === true;
  const place = usePlace(status, feeler);
  const isSettled = useSettled(`${kind} ${JSON.stringify(form)} ${place.text} ${number}`);
  const canStart =
    why === null && isProven && 'params' in order && (!isWide || isToothThere) && !isUnderway;
  return (
    <>
      <Description
        form={form}
        isWide={isWide}
        kind={kind}
        onForm={onForm}
        status={status}
        tool={tool}
      />
      <FeelerSignal name={feeler} status={status} />
      {isWide ? (
        // SAFETY: A face mill is hollow in the middle. Measured there it would come out too short,
        // and every program would go too deep by that much.
        <fieldset className="note" data-tone="danger">
          <p>
            {interpolate(
              de.probing.wideTool[status?.probing?.toolsetter?.tooth_direction ?? 'plus'],
              { tool: number },
            )}
          </p>
          <label className="check">
            <input
              checked={isToothThere}
              onChange={() => setToothThere((before) => !before)}
              type="checkbox"
            />
            <span>{de.probing.toothIsThere}</span>
          </label>
        </fieldset>
      ) : null}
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
          disabled={!canStart || !isSettled}
          onClick={() => {
            if ('params' in order) onStart(order);
          }}
          tone="primary"
        >
          {feeler === 'probe' ? de.probing.start : de.probing.startMeasuring}
        </TouchButton>
      </div>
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
      {reference == null ? null : (
        <p>{interpolate(de.probing.reference, { reference: referenceText(reference) })}</p>
      )}
      {kind === 'calibrate_toolsetter' && tool !== undefined ? (
        <p>
          {interpolate(de.probing.knownLength, {
            length: formatMillimetres(tool.length_mm),
            tool: tool.tool,
          })}
        </p>
      ) : null}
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
            label={de.probing.distance}
            onChange={(distance) => onForm({ ...form, distance })}
            value={form.distance}
          />
        ) : null}
      </>
    );
  }
  return (
    <div className="probing__description">
      <Sketch
        kind={kind}
        sides={isWide ? { tooth_direction: probing?.toolsetter?.tooth_direction } : {}}
      />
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
      label={de.probing.corner}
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
