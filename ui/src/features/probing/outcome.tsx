import { useState, type ReactNode } from 'react';

import {
  axes,
  type Axis,
  type ProbingResult,
  type StatusFields,
  type ToolEntry,
} from '../../api/protocol';
import { DialogNote } from '../../components/dialog-note';
import { NumberField } from '../../components/number-field';
import { TouchButton } from '../../components/touch-button';
import { de, interpolate, rejectionText } from '../../i18n/de';
import { formatMillimetres, parseNumber } from '../../i18n/format';
import { useSettled } from '../../state/press-guard';
import { SystemChoice } from '../setup/system-choice';
import type { CommandSender } from '../setup/use-continuous-jog';
import { useSystemChoice } from '../setup/use-system-choice';
import { farthest } from '../setup/zero-dialog';
import type { Feeler } from './obstacle';

interface OutcomeProps {
  /** `false`, sobald es laut Status gerade nicht geht. */
  canApply: boolean;
  /** Laut Status gilt es nicht mehr. */
  isExpired: boolean;
  onAgain: () => void;
  onClose: () => void;
  /** Speichert ein Werkzeug mit neuen Maßen. Zurück kommt, warum es nicht ging. */
  onSave: ((entry: ToolEntry) => Promise<string | null>) | undefined;
  /** Der Nullpunkt gilt. */
  onZero: (() => void) | undefined;
  origins: StatusFields['origins'] | undefined;
  result: ProbingResult;
  sendCommand: CommandSender;
  tools: readonly ToolEntry[];
  /** Dieser drückt gerade noch gegen etwas. */
  touches: Feeler | null;
}

/** Zeigt, was ein Ablauf ergeben hat, und macht daraus einen Nullpunkt oder ein Maß des Werkzeugs. */
export function Outcome(props: OutcomeProps) {
  const { onAgain, onClose, result, touches } = props;
  if (result.failure !== null) {
    return (
      <>
        <p className="note" data-tone="danger" role="alert">
          {result.failure}
        </p>
        {touches === null ? null : (
          // SAFETY: After „Stopp“ he often still presses against the part, and the next step went on
          // into it.
          <p className="note" data-tone="caution" role="status">
            {de.probing.touches[touches]}
          </p>
        )}
        <div className="dialog__actions">
          <TouchButton onClick={onClose}>{de.dialog.close}</TouchButton>
          <TouchButton onClick={onAgain}>{de.probing.again}</TouchButton>
        </div>
      </>
    );
  }
  if (result.spot !== null) return <SpotOutcome {...props} spot={result.spot} />;
  if (result.kind === 'calibrate_toolsetter') {
    return (
      <>
        <p className="note" data-tone="action" role="status">
          {de.probing.setUp} {shiftText(result.shift_mm)}
        </p>
        <div className="dialog__actions">
          <TouchButton onClick={onClose}>{de.dialog.close}</TouchButton>
        </div>
      </>
    );
  }
  return <MeasureOutcome {...props} />;
}

/**
 * Macht aus der gemessenen Stelle einen Nullpunkt.
 *
 * SAFETY: Whatever was measured moves nothing and changes nothing. Only this button does, in the
 * system named here (B-06, B-176).
 */
function SpotOutcome({
  canApply,
  isExpired,
  onAgain,
  onClose,
  onZero,
  origins,
  result,
  sendCommand,
  spot,
}: OutcomeProps & { spot: NonNullable<ProbingResult['spot']> }) {
  const system = useSystemChoice(origins);
  const [texts, setTexts] = useState<Partial<Record<Axis, string>>>({});
  const measured = axes.filter((axis) => spot[axis] !== undefined);
  const wanted = measured.map((axis) => [axis, parseNumber(texts[axis] ?? '0')] as const);
  const areNumbers = wanted.every(([, value]) => Math.abs(value) <= farthest);
  const { wcs } = system;
  const isSettled = useSettled(`${result.result_id} ${wcs} ${JSON.stringify(texts)}`, 'surpriseMs');
  const { attempt, isUnderway, problem } = useAttempt();
  const apply = () =>
    attempt(async () => {
      const response = await sendCommand('probe.apply', {
        result_id: result.result_id,
        wcs,
        position_mm: Object.fromEntries(wanted),
      });
      if (response.status === 'rejected') return rejectionText(response);
      onZero?.();
      onClose();
      return null;
    });
  const values = wanted.map(([axis, value]) => `${de.axis[axis]} ${formatMillimetres(value)}`);
  return (
    <>
      <dl className="facts">
        {measured.map((axis) => (
          <Fact key={axis} label={interpolate(de.probing.inMachine, { axis: de.axis[axis] })}>
            {spot[axis]}
          </Fact>
        ))}
        {result.diameter_mm === null ? null : (
          <Fact label={de.probing.diameter}>{result.diameter_mm}</Fact>
        )}
      </dl>
      {isExpired ? null : (
        <>
          <SystemChoice {...system} />
          <div className="fields">
            {measured.map((axis) => (
              <NumberField
                key={axis}
                label={interpolate(de.probing.here, { axis: de.axis[axis] })}
                onChange={(text) => setTexts((before) => ({ ...before, [axis]: text }))}
                value={texts[axis] ?? '0'}
              />
            ))}
          </div>
          <p>
            {!canApply
              ? de.setup.zeroNotNow
              : !areNumbers
                ? de.setup.zeroNoNumber
                : wcs === undefined
                  ? system.missing
                  : interpolate(de.probing.applyText, {
                      values: values.join(', '),
                      wcs: wcs.toUpperCase(),
                    })}
          </p>
        </>
      )}
      {problem}
      <Actions
        canTake={canApply && areNumbers && wcs !== undefined && isSettled}
        isExpired={isExpired}
        isUnderway={isUnderway}
        onAgain={onAgain}
        onClose={onClose}
        onTake={apply}
        problem={problem}
      >
        {de.probing.apply}
      </Actions>
    </>
  );
}

/**
 * Übernehmen oder zumachen, und wenn das Ergebnis nicht mehr gilt, noch einmal messen.
 *
 * SAFETY: It used to go back to the first step by itself. Where „Nullpunkt setzen“ had just been lay
 * „Antasten starten“ then, and a finger on its way started the axes.
 */
function Actions({
  canTake,
  children,
  isExpired,
  isUnderway,
  onAgain,
  onClose,
  onTake,
  problem,
}: {
  canTake: boolean;
  children: string;
  isExpired: boolean;
  isUnderway: boolean;
  onAgain: () => void;
  onClose: () => void;
  onTake: () => void;
  problem: ReactNode;
}) {
  const mayGoOn = useSettled(isExpired ? 'expired' : null, 'surpriseMs');
  // Ist er noch unterwegs oder blieb die Antwort aus, gilt es vielleicht deshalb nicht mehr.
  const isGone = isExpired && !isUnderway;
  return (
    <>
      {isGone && problem === null ? (
        <p className="note" data-tone="caution" role="status">
          {de.probing.gone}
        </p>
      ) : null}
      <div className="dialog__actions">
        <TouchButton onClick={onClose}>{de.dialog.close}</TouchButton>
        {isGone ? (
          <TouchButton disabled={!mayGoOn} onClick={onAgain}>
            {de.probing.again}
          </TouchButton>
        ) : (
          <TouchButton disabled={!canTake || isUnderway} onClick={onTake} tone="primary">
            {children}
          </TouchButton>
        )}
      </div>
    </>
  );
}

/** Vergleicht das gemessene Maß mit der Werkzeugtabelle und trägt es dort ein. */
function MeasureOutcome({ isExpired, onAgain, onClose, onSave, result, tools }: OutcomeProps) {
  const isLength = result.length_mm !== null;
  const value = result.length_mm ?? result.diameter_mm ?? 0;
  const entry = tools.find(({ tool }) => tool === result.tool);
  const before = isLength ? entry?.length_mm : entry?.diameter_mm;
  const isSettled = useSettled(result.result_id, 'surpriseMs');
  const { attempt, isUnderway, problem } = useAttempt();
  const save = () =>
    attempt(async () => {
      if (entry === undefined || onSave === undefined) return de.tools.updateError;
      return onSave({ ...entry, [isLength ? 'length_mm' : 'diameter_mm']: value });
    });
  return (
    <>
      <dl className="facts">
        <Fact
          label={interpolate(isLength ? de.probing.length : de.probing.tip, {
            tool: result.tool ?? '',
          })}
        >
          {value}
        </Fact>
        {before === undefined ? null : (
          <>
            <Fact label={de.probing.inTable}>{before}</Fact>
            <Fact isDifference label={de.probing.difference}>
              {value - before}
            </Fact>
          </>
        )}
      </dl>
      {problem}
      <Actions
        canTake={entry !== undefined && onSave !== undefined && isSettled}
        isExpired={isExpired}
        isUnderway={isUnderway}
        onAgain={onAgain}
        onClose={onClose}
        onTake={save}
        problem={problem}
      >
        {de.probing.save}
      </Actions>
    </>
  );
}

/** Ein gemessenes Maß in mm. Ein Unterschied bekommt immer sein Vorzeichen. */
function Fact({
  children,
  isDifference = false,
  label,
}: {
  children: number | undefined;
  isDifference?: boolean;
  label: string;
}) {
  const text = formatMillimetres(children ?? 0);
  const value = isDifference && (children ?? 0) > 0 && text !== '0' ? `+${text}` : text;
  return (
    <div>
      <dt>{label}</dt>
      <dd>{interpolate(de.probing.millimetres, { value: value.replace(/^-/, '−') })}</dd>
    </div>
  );
}

/** Um wie viel der Messtaster jetzt anders liegt als beim letzten Einrichten. */
function shiftText(shift_mm: number | null): string {
  if (shift_mm === null) return '';
  const { higher, lower, same } = de.probing.shifted;
  const shift = formatMillimetres(Math.abs(shift_mm));
  if (shift === '0') return same;
  return interpolate(shift_mm > 0 ? higher : lower, { shift });
}

/** Führt etwas aus, das scheitern kann, immer nur einmal zugleich, und zeigt, warum es nicht ging. */
function useAttempt(): {
  attempt: (action: () => Promise<string | null>) => void;
  isUnderway: boolean;
  problem: ReactNode;
} {
  const [isUnderway, setUnderway] = useState(false);
  const [failure, setFailure] = useState<{ count: number; text: string } | null>(null);
  const run = async (action: () => Promise<string | null>) => {
    setUnderway(true);
    let text: string | null;
    try {
      text = await action();
    } catch {
      text = de.localErrors.connectionLost;
    }
    setUnderway(false);
    setFailure((last) => (text === null ? null : { count: (last?.count ?? 0) + 1, text }));
  };
  return {
    attempt: (action) => void run(action),
    isUnderway,
    problem:
      failure === null ? null : (
        <DialogNote key={failure.count} tone="danger">
          {failure.text}
        </DialogNote>
      ),
  };
}
