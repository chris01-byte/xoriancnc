import { useState, type FormEvent } from 'react';

import { toolTypes, type ToolEntry, type ToolType } from '../../api/protocol';
import { Choice } from '../../components/choice';
import { ConfirmDialog } from '../../components/confirm-dialog';
import { Dialog } from '../../components/dialog';
import { TouchButton } from '../../components/touch-button';
import { de, interpolate } from '../../i18n/de';
import { formatMillimetres } from '../../i18n/format';

interface ToolEditorProps {
  /** `null`, um ein neues anzulegen. */
  entry: ToolEntry | null;
  onCancel: () => void;
  onSave: (entry: ToolEntry) => void;
  /** Warum das letzte Speichern nicht ging. */
  problem: string | null;
  /** Die anderen Werkzeuge. Nummer und Tasche gibt es nur einmal. */
  taken: readonly ToolEntry[];
  /** Warum sich die Höhe gerade nicht übernehmen lässt, `null`, wenn es geht. */
  touchOffProblem: string | null;
  /** Die jetzige Höhe über dem Nullpunkt, `undefined`, wenn sie nicht zu lesen ist. */
  workZ: number | undefined;
}

type ToolDraft = Record<Exclude<keyof ToolEntry, 'type'>, string> & { type: ToolType };

/** Ein Werkzeug anlegen oder ändern. */
export function ToolEditor({
  entry,
  onCancel,
  onSave,
  problem,
  taken,
  touchOffProblem,
  workZ,
}: ToolEditorProps) {
  const [draft, setDraft] = useState<ToolDraft>(() => toDraft(entry));
  const [invalid, setInvalid] = useState<string | null>(null);
  /** Die Höhe beim Öffnen der Rückfrage. Bestätigt wird genau, was dort steht. */
  const [touchOff, setTouchOff] = useState<number | null>(null);
  const update = (change: Partial<ToolDraft>) => setDraft((current) => ({ ...current, ...change }));
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const parsed = parseDraft(draft);
    const why = parsed === null ? de.tools.invalid : clash(parsed, taken);
    setInvalid(why);
    if (parsed !== null && why === null) onSave(parsed);
  };
  const field = (key: Exclude<keyof ToolDraft, 'type' | 'comment'>, label: string) => (
    <label className="field">
      <span>{label}</span>
      <input
        inputMode={key === 'tool' || key === 'pocket' ? 'numeric' : 'decimal'}
        onChange={(event) => update({ [key]: event.currentTarget.value })}
        required
        value={draft[key]}
      />
    </label>
  );

  return (
    <>
      <Dialog
        onCancel={onCancel}
        title={entry === null ? de.tools.createTitle : de.tools.editTitle}
      >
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
            disabled={touchOffProblem !== null}
            onClick={() => {
              if (workZ !== undefined) setTouchOff(workZ);
            }}
          >
            {de.tools.touchOff}
          </TouchButton>
          {touchOffProblem === null ? null : (
            <p className="note" data-tone="caution">
              {interpolate(de.tools.touchOffLocked, { reason: touchOffProblem })}
            </p>
          )}
          <label className="field field--wide">
            <span>{de.tools.comment}</span>
            <input
              maxLength={120}
              onChange={(event) => update({ comment: event.currentTarget.value })}
              value={draft.comment}
            />
          </label>
          {invalid !== null || problem !== null ? (
            <p className="note" data-tone="danger" role="alert">
              {invalid ?? problem}
            </p>
          ) : null}
          <div className="dialog__actions">
            <TouchButton onClick={onCancel}>{de.common.cancel}</TouchButton>
            <TouchButton tone="primary" type="submit">
              {de.tools.save}
            </TouchButton>
          </div>
        </form>
      </Dialog>
      {/* SAFETY: Without a known position there is no length to take, least of all 0. */}
      {touchOff !== null && touchOffProblem === null ? (
        <ConfirmDialog
          confirmLabel={de.tools.touchOffConfirm}
          onCancel={() => setTouchOff(null)}
          onConfirm={() => {
            update({ length_mm: String(touchOff) });
            setTouchOff(null);
          }}
          text={interpolate(de.tools.touchOffText, { z: formatMillimetres(touchOff) })}
          title={de.tools.touchOffTitle}
        />
      ) : null}
    </>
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
  const length_mm = toNumber(texts.length_mm);
  const diameter_mm = toNumber(texts.diameter_mm);
  const isValid =
    [tool, pocket].every((number) => Number.isInteger(number) && number >= 1 && number <= 9999) &&
    Math.abs(length_mm) <= 1000 &&
    diameter_mm > 0 &&
    diameter_mm <= 500 &&
    comment.length <= 120 &&
    !/[\r\n\0]/.test(comment);
  return isValid ? { tool, pocket, type, length_mm, diameter_mm, comment } : null;
}

/** Mit Komma oder Punkt. Was keine Zahl ist, erfüllt danach keine Bedingung. */
function toNumber(text: string): number {
  return text.trim() === '' ? Number.NaN : Number(text.replace(',', '.'));
}
