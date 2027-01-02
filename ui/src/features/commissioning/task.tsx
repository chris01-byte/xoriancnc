import { useState } from 'react';

import type { ProofEntry } from '../../api/commissioning';
import type { RunningProof, StatusData } from '../../api/protocol';
import { HoldButton } from '../../components/hold-button';
import { NumberField } from '../../components/number-field';
import { TouchButton } from '../../components/touch-button';
import { de, interpolate } from '../../i18n/de';
import { formatMillimetres, parseNumber } from '../../i18n/format';
import { DirectionSketch } from './direction-sketch';
import { axisOf, instructionFor, itemLabel } from './labels';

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
  onAnswer: (proof: string, answer: Answer) => void;
  /** Denselben Punkt von vorn. */
  onBeginAgain: (proof: string) => void;
  onMeasure: (proof: string, measuredMm: number) => void;
  onRunSpindle: (direction: 'cw' | 'ccw', rpm: number) => void;
  /** Ob die Spindel gerade anlaufen kann. */
  canRun: boolean;
  running: RunningProof;
  status: StatusData | null;
}

/**
 * Der Auftrag, auf den der Service gerade wartet, und die Fragen, die nur ein Mensch beantworten kann.
 *
 * SAFETY: There is no key for „done“. Whether the switch was pressed shows at the input and nowhere
 * else, and the next task comes by itself (ADR-0042).
 */
export function Task(props: TaskProps) {
  const { item, running } = props;
  const { task, detail } = instructionFor(running, item);
  const texts = de.commissioning;
  return (
    <section aria-label={task} aria-live="polite" className="task" data-step={running.step}>
      <p className="task__order">{task}</p>
      {detail === null ? null : <p className="task__detail">{detail}</p>}
      <p className="task__signals">
        {running.tripped === null || running.proof === null ? null : (
          <span data-state={running.tripped ? 'notable' : 'normal'}>
            {running.proof === 'estop'
              ? texts.estopChain[running.tripped ? 'open' : 'closed']
              : `${itemLabel(running.proof)}: ${texts.signal[running.tripped ? 'tripped' : 'free']}`}
          </span>
        )}
        {running.moved_mm === null ? null : (
          <span>{interpolate(texts.moved, { distance: formatMillimetres(running.moved_mm) })}</span>
        )}
      </p>
      {running.hint === null ? null : (
        <p className="note" data-tone="caution">
          {running.hint}
        </p>
      )}
      <Questions {...props} />
    </section>
  );
}

function Questions({
  canRun,
  onAnswer,
  onBeginAgain,
  onMeasure,
  onRunSpindle,
  running,
  status,
}: TaskProps) {
  const texts = de.commissioning;
  const { moved_mm: moved, other_terminal: other, proof, step } = running;
  if (proof === null) return null;
  const answer = (given: Answer, text: string, tone?: 'primary') => (
    <TouchButton key={given} onClick={() => onAnswer(proof, given)} tone={tone}>
      {text}
    </TouchButton>
  );
  const kind = proof.split('.')[0];
  const axis = axisOf(proof);
  if (other !== null) {
    // SAFETY: Only he knows whether he pressed the right one. Without the question the wrong input
    // would go into the profile as soon as somebody leaned on another switch.
    return (
      <div className="note" data-tone="caution">
        <p>{interpolate(texts.otherTerminal, { number: other })}</p>
        {answer(
          'this_switch',
          interpolate(texts.isThisSwitch, { item: itemLabel(proof), number: other }),
        )}
      </div>
    );
  }
  if (step === 'compare') {
    return <div className="task__answers">{answer('compared', texts.compared, 'primary')}</div>;
  }
  if (step === 'answer' && (kind === 'switch' || kind === 'fault')) {
    return (
      <div className="task__answers">
        <TouchButton onClick={() => onBeginAgain(proof)} tone="primary">
          {texts.beginAgain}
        </TouchButton>
        {answer('inverted', texts.isInverted)}
      </div>
    );
  }
  if (step === 'answer' && kind === 'direction' && axis !== null) {
    const direction = (moved ?? 0) < 0 ? 'minus' : 'plus';
    return (
      <>
        <div className="task__direction">
          <DirectionSketch axis={axis} direction={direction} />
          <p>{texts.wayOf[axis][direction]}</p>
        </div>
        <div className="task__answers">
          {answer('as_shown', texts.asShown)}
          {answer('reversed', texts.reversed)}
          {answer('did_not_move', texts.didNotMove)}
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
        <SpindleRun
          canRun={canRun}
          onRun={(rpm) => onRunSpindle(proof === 'spindle.ccw' ? 'ccw' : 'cw', rpm)}
          rpm={status?.spindle?.rpm_set ?? 0}
        />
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

/** SAFETY: The spindle starts, and somebody looks at it from close by. So the key has to be held. */
function SpindleRun({
  canRun,
  onRun,
  rpm,
}: {
  canRun: boolean;
  onRun: (rpm: number) => void;
  rpm: number;
}) {
  const [text, setText] = useState(rpm > 0 ? formatMillimetres(rpm) : '');
  const wanted = parseNumber(text);
  return (
    <div className="task__answers">
      <NumberField isWhole label={de.commissioning.speed} onChange={setText} value={text} />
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
