import { useEffect, useRef, useState } from 'react';

import type { ProofEntry, SpindleSpeeds } from '../../api/commissioning';
import type { RunningProof, StatusData } from '../../api/protocol';
import { HoldButton } from '../../components/hold-button';
import { NumberField } from '../../components/number-field';
import { TouchButton } from '../../components/touch-button';
import { de, interpolate } from '../../i18n/de';
import { formatMillimetres, formatWhole, parseNumber } from '../../i18n/format';
import { DirectionSketch } from './direction-sketch';
import { axisOf, instructionFor, isDriveOntoSwitch, itemLabel, switchLabel } from './labels';

/** Was der Bediener zu einem Punkt sagen kann. */
export type Answer =
  | 'this_switch'
  | 'inverted'
  | 'compared'
  | 'as_shown'
  | 'reversed'
  | 'did_not_move'
  | 'right_way'
  | 'wrong_way'
  | 'did_not_turn';

interface TaskProps {
  item: ProofEntry | undefined;
  /** `terminal`: Diese Nummer stand dabei auf der Taste. */
  onAnswer: (proof: string, answer: Answer, terminal?: number) => void;
  /** Denselben Punkt von vorn. */
  onBeginAgain: (proof: string) => void;
  onMeasure: (proof: string, measuredMm: number) => void;
  onRunSpindle: (direction: 'cw' | 'ccw', rpm: number) => void;
  /** Ob die Spindel gerade anlaufen kann. */
  canRun: boolean;
  running: RunningProof;
  /** Womit sie laufen kann. `null`, solange der Service es noch nicht gesagt hat. */
  speeds: SpindleSpeeds | null;
  status: StatusData | null;
}

/**
 * Der Auftrag, auf den der Service gerade wartet, und die Fragen, die nur ein Mensch beantworten kann.
 *
 * SAFETY: There is no key for „done“. Whether the switch was pressed shows at the input and nowhere
 * else, and the next task comes by itself (ADR-0042).
 */
export function Task(props: TaskProps) {
  const { item, running, status } = props;
  const axis = running.proof === null ? null : axisOf(running.proof);
  const { task, detail } = instructionFor(running, item, {
    isControlDown: status === null,
    isSetByHand: axis !== null && status?.axes?.[axis].homing.method === 'manual',
  });
  const texts = de.commissioning;
  // Auf einem schmalen Bildschirm stand er weit über der Taste, die ihn beginnt.
  const surface = useRef<HTMLElement>(null);
  useEffect(() => {
    surface.current?.scrollIntoView({ block: 'nearest' });
  }, []);
  return (
    <section
      aria-label={task}
      aria-live="polite"
      className="task"
      data-step={running.step}
      ref={surface}
    >
      <p className="task__order">{task}</p>
      {detail === null ? null : <p className="task__detail">{detail}</p>}
      {/* Nach einer Fahrt auf den Schalter sagt der Hinweis, wer sich gemeldet hat. Mehr daneben schob
          die Antworten aus dem Bild. */}
      {running.step === 'answer' && isDriveOntoSwitch(running.proof ?? '') ? null : (
        <p className="task__signals">
          {running.tripped === null || running.proof === null ? null : (
            <span data-state={running.tripped ? 'notable' : 'normal'}>
              {running.proof === 'estop'
                ? texts.estopChain[running.tripped ? 'open' : 'closed']
                : `${switchLabel(running.proof)}: ${texts.signal[running.tripped ? 'tripped' : 'free']}`}
            </span>
          )}
          {running.moved_mm === null ? null : (
            <span>
              {interpolate(texts.moved, { distance: formatMillimetres(running.moved_mm) })}
            </span>
          )}
        </p>
      )}
      {running.hint === null ? null : (
        <p className="note" data-tone="caution">
          {running.hint}
        </p>
      )}
      <Questions {...props} />
    </section>
  );
}

/** Was sich von vorn beginnen lässt, wenn dabei etwas dazwischenkam. */
const canBeginAgain = ['estop', 'switch', 'fault', 'scale'];

function Questions({
  canRun,
  onAnswer,
  onBeginAgain,
  onMeasure,
  onRunSpindle,
  running,
  speeds,
}: TaskProps) {
  const texts = de.commissioning;
  const { moved_mm: moved, other_terminal: other, proof, step, tripped } = running;
  if (proof === null || step === 'abandoned') return null;
  const answer = (given: Answer, text: string, tone?: 'primary') => (
    <TouchButton key={given} onClick={() => onAnswer(proof, given)} tone={tone}>
      {text}
    </TouchButton>
  );
  const kind = proof.split('.')[0] ?? '';
  const axis = axisOf(proof);
  if (other !== null) {
    // SAFETY: Only he knows whether he pressed the right one. Without the question the wrong input
    // would go into the profile as soon as somebody leaned on another switch. The number on the key
    // goes with the answer: Another terminal may have reported by then (B-411).
    const label = kind === 'estop' ? texts.isThisWire : texts.isThisSwitch;
    return (
      <div className="note" data-tone="caution">
        <p>{interpolate(texts.otherTerminal, { number: other })}</p>
        <TouchButton key={other} onClick={() => onAnswer(proof, 'this_switch', other)}>
          {interpolate(label, { item: itemLabel(proof), number: other })}
        </TouchButton>
      </div>
    );
  }
  if (step === 'compare') {
    return <div className="task__answers">{answer('compared', texts.compared, 'primary')}</div>;
  }
  const fromTheStart = (
    <TouchButton onClick={() => onBeginAgain(proof)} tone="primary">
      {texts.beginAgain}
    </TouchButton>
  );
  if (step === 'answer' && (kind === 'switch' || kind === 'fault')) {
    // SAFETY: What the key says has to be wrong for somebody who just pressed too early. So it names
    // what is right now, and not what was a moment ago (B-439).
    return (
      <div className="task__answers">
        {fromTheStart}
        {answer('inverted', texts.isInverted[kind][tripped ? 'tripped' : 'free'])}
      </div>
    );
  }
  if (canBeginAgain.includes(kind) && running.hint !== null) {
    return <div className="task__answers">{fromTheStart}</div>;
  }
  if (step === 'answer' && (kind === 'direction' || kind === 'stop') && axis !== null) {
    const direction = (moved ?? 0) < 0 ? 'minus' : 'plus';
    return (
      <>
        <div className="task__direction">
          <DirectionSketch axis={axis} direction={direction} />
          <p>{texts.wayOf[axis][direction]}</p>
        </div>
        <div className="task__answers">
          {kind === 'stop' ? (
            <>
              {answer('as_shown', texts.yesAsShown)}
              {answer('reversed', texts.noReversed)}
            </>
          ) : (
            <>
              {answer('as_shown', texts.asShown)}
              {answer('reversed', texts.reversed)}
              {answer('did_not_move', texts.didNotMove)}
            </>
          )}
        </div>
      </>
    );
  }
  if (step === 'measure') {
    return <Measurement key={proof} onTake={(value) => onMeasure(proof, value)} />;
  }
  if (kind === 'spindle' && (step === 'run' || step === 'answer')) {
    return (
      <>
        {step === 'answer' ? (
          <div className="task__answers">
            {answer('right_way', texts.rightWay)}
            {answer('wrong_way', texts.wrongWay)}
            {answer('did_not_turn', texts.didNotTurn)}
          </div>
        ) : null}
        {speeds === null ? null : (
          <SpindleRun
            canRun={canRun}
            onRun={(rpm) => onRunSpindle(proof === 'spindle.ccw' ? 'ccw' : 'cw', rpm)}
            speeds={speeds}
          />
        )}
      </>
    );
  }
  return null;
}

function Measurement({ onTake }: { onTake: (value: number) => void }) {
  const [text, setText] = useState('');
  const value = parseNumber(text);
  return (
    <div className="task__answers">
      <NumberField label={de.commissioning.measured} onChange={setText} value={text} />
      <TouchButton
        disabled={!Number.isFinite(value) || value < 0}
        onClick={() => {
          onTake(value);
          setText('');
        }}
        tone="primary"
      >
        {de.commissioning.take}
      </TouchButton>
    </div>
  );
}

/**
 * Die kleinste Drehzahl. Kennt das Profil keine, ein Zehntel der größten.
 *
 * SAFETY: Whoever looks at her from close by begins slowly.
 */
function slowest({ highest_rpm: highest, lowest_rpm: lowest }: SpindleSpeeds): number {
  return Math.max(lowest, Math.min(highest, Math.ceil(highest / 1000) * 100));
}

/**
 * SAFETY: The spindle starts, and somebody looks at it from close by. So the key has to be held. And
 * where only a relay switches her, there is no field for a speed: 1000 was typed, and she started
 * with 24000 (B-413).
 */
function SpindleRun({
  canRun,
  onRun,
  speeds,
}: {
  canRun: boolean;
  onRun: (rpm: number) => void;
  speeds: SpindleSpeeds;
}) {
  const { highest_rpm: highest, is_fixed: isFixed } = speeds;
  const [text, setText] = useState(formatMillimetres(slowest(speeds)));
  const wanted = isFixed ? highest : parseNumber(text);
  return (
    <div className="task__answers">
      {isFixed ? (
        <p>
          <strong>{interpolate(de.commissioning.fixedSpeed, { rpm: formatWhole(highest) })}</strong>
        </p>
      ) : (
        <NumberField isWhole label={de.commissioning.speed} onChange={setText} value={text} />
      )}
      <HoldButton disabled={!canRun || !(wanted > 0)} onHeld={() => onRun(wanted)}>
        {de.commissioning.runNow}
      </HoldButton>
      {!canRun ? (
        <p>{de.commissioning.cannotRun}</p>
      ) : wanted > 0 ? null : (
        <p>{de.commissioning.needsSpeed}</p>
      )}
    </div>
  );
}
