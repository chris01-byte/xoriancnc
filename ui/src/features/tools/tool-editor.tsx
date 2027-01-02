import { useState, type FormEvent } from 'react';

import {
  isLengthFromPosition,
  toolTypes,
  type LengthReference,
  type ToolEntry,
  type ToolType,
} from '../../api/protocol';
import { Choice } from '../../components/choice';
import { Dialog } from '../../components/dialog';
import { DialogNote } from '../../components/dialog-note';
import { NumberField } from '../../components/number-field';
import { TouchButton } from '../../components/touch-button';
import { de, interpolate, rejectionText } from '../../i18n/de';
import { formatMillimetres, parseNumber } from '../../i18n/format';
import { useSettled } from '../../state/press-guard';
import { useStandingStill } from '../../state/use-standing-still';
import type { CommandSender } from '../setup/use-continuous-jog';
import { referenceText } from './reference-text';

interface ToolEditorProps {
  /** Dort steht Z, in Maschinenkoordinaten. `undefined`, solange das nicht zu lesen ist. */
  at: number | undefined;
  /** `null`, um ein neues anzulegen. */
  entry: ToolEntry | null;
  /** Das letzte Speichern ist noch unterwegs. */
  isSaving: boolean;
  onCancel: () => void;
  onSave: (entry: ToolEntry) => void;
  /** Warum das letzte Speichern nicht ging. */
  problem: string | null;
  sendCommand: CommandSender;
  /** Die anderen Werkzeuge. Nummer und Tasche gibt es nur einmal. */
  taken: readonly ToolEntry[];
  /** Warum sich die Länge gerade nicht aus der Z-Position nehmen lässt, `null`, wenn es geht. */
  touchOffProblem: string | null;
}

/** Die Länge, die der Service eben genannt hat, oder warum nicht. */
type Measured = { length_mm: number; reference: LengthReference } | { problem: string };

type ToolDraft = Record<Exclude<keyof ToolEntry, 'type'>, string> & { type: ToolType };

/** Ein Werkzeug anlegen oder ändern. */
export function ToolEditor({
  at,
  entry,
  isSaving,
  onCancel,
  onSave,
  problem,
  sendCommand,
  taken,
  touchOffProblem,
}: ToolEditorProps) {
  const [draft, setDraft] = useState<ToolDraft>(() => toDraft(entry));
  const [invalid, setInvalid] = useState<string | null>(null);
  const [measured, setMeasured] = useState<Measured | null>(null);
  /** Wie oft jemand speichern wollte. Jede Absage rollt neu ins Bild. */
  const [attempts, setAttempts] = useState(0);
  const here = useStandingStill(at);
  // SAFETY: Another window drove Z up, and 2 ms after it had stopped the finger that was already on its
  // way took the length from there. It was 1 mm too long (B-320).
  const isSettled = useSettled(`${here.at}`);
  /** Dort stand Z, als jemand zuletzt gemessen hat. */
  const [measuredAt, setMeasuredAt] = useState<number>();
  /**
   * SAFETY: The service calculates it, in machine coordinates. This page once took the position in
   * the chosen coordinate system, with whatever length was in force (B-41, B-118).
   */
  const measure = async () => {
    const before = draft.length_mm;
    setMeasured(null);
    setMeasuredAt(here.at);
    try {
      const response = await sendCommand('tool.length_from_position', {});
      if (response.status === 'rejected') return setMeasured({ problem: rejectionText(response) });
      const { data } = response;
      if (!isLengthFromPosition(data)) {
        return setMeasured({ problem: de.localErrors.invalidServiceResponse });
      }
      setMeasured(data);
      // SAFETY: On a slow line the answer replaced a length that somebody had typed since.
      setDraft((current) =>
        current.length_mm === before ? { ...current, length_mm: String(data.length_mm) } : current,
      );
    } catch {
      setMeasured({ problem: de.localErrors.connectionLost });
    }
  };
  const update = (change: Partial<ToolDraft>) => setDraft((current) => ({ ...current, ...change }));
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const parsed = parseDraft(draft);
    const why = parsed === null ? de.tools.invalid : clash(parsed, taken);
    setInvalid(why);
    setAttempts((count) => count + 1);
    if (parsed !== null && why === null) onSave(parsed);
  };
  const field = (key: Exclude<keyof ToolDraft, 'type' | 'comment'>, label: string) => (
    <NumberField
      isWhole={key === 'tool' || key === 'pocket'}
      label={label}
      onChange={(text) => update({ [key]: text })}
      required
      value={draft[key]}
    />
  );

  const refusal = invalid ?? problem;

  return (
    <Dialog onCancel={onCancel} title={entry === null ? de.tools.createTitle : de.tools.editTitle}>
      <form className="fields" onSubmit={submit}>
        {field('tool', de.tools.number)}
        {field('pocket', de.tools.pocket)}
        <Choice
          className="field--wide"
          label={de.tools.type}
          onChoose={(type) => update({ type })}
          options={toolTypes.map((type) => [type, de.tools.types[type]])}
          showsLabel
          value={draft.type}
        />
        {field('diameter_mm', de.tools.diameter)}
        {field('length_mm', de.tools.length)}
        <TouchButton
          disabled={touchOffProblem !== null || !isSettled}
          onClick={() => void measure()}
        >
          {de.tools.touchOff}
        </TouchButton>
        {here.hasMoved && here.at !== measuredAt ? (
          <DialogNote key={here.at} tone="caution">
            {de.tools.heightMoved}
          </DialogNote>
        ) : null}
        <MeasuredNote measured={measured} why={touchOffProblem} />
        <label className="field field--wide">
          <span>{de.tools.comment}</span>
          <input
            maxLength={120}
            onChange={(event) => update({ comment: event.currentTarget.value })}
            value={draft.comment}
          />
        </label>
        {refusal === null ? null : (
          <DialogNote key={`${attempts} ${refusal}`} tone="danger">
            {refusal}
          </DialogNote>
        )}
        <div className="dialog__actions">
          <TouchButton onClick={onCancel}>{de.common.cancel}</TouchButton>
          <TouchButton disabled={isSaving} tone="primary" type="submit">
            {de.tools.save}
          </TouchButton>
        </div>
      </form>
    </Dialog>
  );
}

/**
 * Woher die Länge kommt, oder warum es gerade keine gibt.
 *
 * SAFETY: On a low screen the refusal appeared below the keys, and the length of before stood there as
 * if it had just been taken over.
 */
function MeasuredNote({ measured, why }: { measured: Measured | null; why: string | null }) {
  if (measured !== null && 'length_mm' in measured) {
    const { length_mm, reference } = measured;
    return (
      <DialogNote key={length_mm} tone="action">
        {interpolate(de.tools.touchOffDone, {
          length: formatMillimetres(length_mm),
          reference: referenceText(reference),
        })}
      </DialogNote>
    );
  }
  const locked = (problem: string) => interpolate(de.tools.touchOffLocked, { reason: problem });
  if (measured !== null) {
    return (
      <DialogNote key={measured.problem} tone="caution">
        {locked(measured.problem)}
      </DialogNote>
    );
  }
  return why === null ? (
    <p className="hint">{de.tools.touchOffHint}</p>
  ) : (
    <p className="note" data-tone="caution">
      {locked(why)}
    </p>
  );
}

function toDraft(entry: ToolEntry | null): ToolDraft {
  return {
    tool: entry === null ? '' : String(entry.tool),
    pocket: entry === null ? '' : String(entry.pocket),
    type: entry?.type ?? 'end_mill',
    length_mm: entry === null ? '' : String(entry.length_mm),
    diameter_mm: entry === null ? '' : String(entry.diameter_mm),
    comment: entry?.comment ?? '',
  };
}

/** Sage, was davon es schon gibt, `null`, wenn beides frei ist. */
function clash({ tool, pocket }: ToolEntry, taken: readonly ToolEntry[]): string | null {
  if (taken.some((other) => other.tool === tool)) {
    return interpolate(de.tools.numberTaken, { tool });
  }
  const owner = taken.find((other) => other.pocket === pocket);
  return owner === undefined
    ? null
    : interpolate(de.tools.pocketTaken, { pocket, tool: owner.tool });
}

function parseDraft({ comment, type, ...texts }: ToolDraft): ToolEntry | null {
  const tool = Number(texts.tool);
  const pocket = Number(texts.pocket);
  const length_mm = parseNumber(texts.length_mm);
  const diameter_mm = parseNumber(texts.diameter_mm);
  const isValid =
    [tool, pocket].every((number) => Number.isInteger(number) && number >= 1 && number <= 9999) &&
    Math.abs(length_mm) <= 1000 &&
    diameter_mm > 0 &&
    diameter_mm <= 500 &&
    comment.length <= 120 &&
    !/[\r\n\0]/.test(comment);
  return isValid ? { tool, pocket, type, length_mm, diameter_mm, comment } : null;
}
