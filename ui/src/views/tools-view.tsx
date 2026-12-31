import { useRef, useState } from 'react';

import type { ProbingKind, StatusData, ToolEntry, ToolTable } from '../api/protocol';
import { ConfirmDialog } from '../components/confirm-dialog';
import { LockedDialog } from '../components/locked-dialog';
import { Pane } from '../components/pane';
import { Softkey, Softkeys } from '../components/softkeys';
import { TouchButton } from '../components/touch-button';
import { ProbingDialog } from '../features/probing/probing-dialog';
import type { CommandSender } from '../features/setup/use-continuous-jog';
import { DeviationsDialog } from '../features/tools/deviations-dialog';
import { InSpindleDialog } from '../features/tools/in-spindle-dialog';
import { LengthReferenceDialog } from '../features/tools/length-reference-dialog';
import { ToolEditor } from '../features/tools/tool-editor';
import { de, interpolate } from '../i18n/de';
import { formatMillimetres } from '../i18n/format';
import { isAllowed } from '../state/action-availability';
import type { ToolTableState } from '../state/use-tool-table';

interface ToolsViewProps {
  sendCommand: CommandSender;
  status: StatusData | null;
  toolTable: ToolTableState;
}

type Kind = 'create' | 'edit' | 'delete' | 'measure' | 'deviations' | 'spindle' | 'height';

/**
 * Ein offener Dialog, mit dem, was der Bediener beim Öffnen vor sich hatte.
 *
 * SAFETY: Each change replaces the whole table, and is based on what the operator had seen. If it has
 * changed since, the service refuses it (B-95). Only what they had chosen is changed, even if another
 * window has deleted it by now.
 */
interface Open {
  /** Das ausgewählte Werkzeug, `null` für ein neues und wenn keines ausgewählt war. */
  entry: ToolEntry | null;
  id: number;
  kind: Kind;
  table: ToolTable | null;
}

/** Die Werkzeugtabelle, so wie der Service sie führt. */
export function ToolsView({ sendCommand, status, toolTable }: ToolsViewProps) {
  const { error, replace, table } = toolTable;
  const [selectedNumber, setSelectedNumber] = useState<number | null>(null);
  const [open, setOpen] = useState<Open | null>(null);
  /** Warum die letzte Änderung nicht ging. Ein neuer Dialog weiß davon nichts. */
  const [problem, setProblem] = useState<string | null>(null);
  /** Zählt die Dialoge. Was erst nach einer Weile fertig wird, gilt nur für seinen eigenen. */
  const dialogs = useRef(0);
  /** Von diesem Dialog ist eine Tabelle unterwegs. */
  const [saving, setSaving] = useState<number | null>(null);
  // Fällt die Steuerung aus, ist beides hinfällig. Von selbst kommt der Dialog danach nicht wieder.
  if (status?.tool === undefined && (open?.kind === 'spindle' || open?.kind === 'height')) {
    setOpen(null);
  }
  const tools = table?.tools ?? [];
  const selected = tools.find(({ tool }) => tool === selectedNumber) ?? null;
  const show = (kind: Kind) => {
    dialogs.current += 1;
    setProblem(null);
    const entry = kind === 'create' ? null : selected;
    setOpen({ entry, id: dialogs.current, kind, table });
  };
  /**
   * SAFETY: Only this one. „So ist es“ had been answered late, and closed the editor that somebody
   * had opened in the meantime.
   */
  const close = ({ id }: Open) => {
    setOpen((now) => (now?.id === id ? null : now));
    setProblem((why) => (dialogs.current === id ? null : why));
  };
  const deviating = table?.deviations ?? [];
  /**
   * SAFETY: First of all somebody decides about the measured ones. With another tool the old length
   * was sent along as well, and the next program went too deep. The service refuses that (B-296).
   */
  const change = (kind: Kind) => show(deviating.length === 0 ? kind : 'deviations');
  // SAFETY: Without the present one a change would delete all the others.
  const canChange = table !== null && isAllowed(status, 'tool.table.update');
  const measurable = whatToMeasure(status);

  /**
   * Speichere die ganze Tabelle. Zurück kommt, ob dieser Dialog damit fertig ist.
   *
   * SAFETY: Only once at a time. On a slow line the second press was refused, because the first had
   * changed the table, and that stood there in red although everything was saved (B-317).
   */
  const saveAll = async (dialog: Open, next: readonly ToolEntry[]): Promise<boolean> => {
    setSaving(dialog.id);
    const why = dialog.table === null ? de.tools.updateError : await replace(next, dialog.table);
    setSaving((now) => (now === dialog.id ? null : now));
    // SAFETY: On a slow line somebody was typing the length of T2 when T1 was saved, and lost it.
    if (dialog.id !== dialogs.current) return false;
    setProblem(why);
    if (why === null) close(dialog);
    return why === null;
  };
  const save = async (dialog: Open, entry: ToolEntry) => {
    if (await saveAll(dialog, [...othersThan(dialog.entry, dialog), entry])) {
      setSelectedNumber(entry.tool);
    }
  };
  /** Trage ein gemessenes Maß ein. Zurück kommt, warum es nicht ging. */
  const saveMeasured = async (dialog: Open, entry: ToolEntry): Promise<string | null> => {
    if (dialog.table === null) return de.tools.updateError;
    const why = await replace([...othersThan(entry, dialog), entry], dialog.table);
    if (why === null) {
      setSelectedNumber(entry.tool);
      close(dialog);
    }
    return why;
  };
  const remove = async (dialog: Open) => {
    setOpen(null);
    await saveAll(dialog, othersThan(dialog.entry, dialog));
  };

  return (
    <section aria-label={de.navigation.tools} className="tools-view">
      <Pane aside={<span>{de.tools.unit}</span>} className="tool-table" title={de.tools.title}>
        {open !== null || (problem ?? error) === null ? null : (
          <p className="note" data-tone="danger" role="alert">
            {problem ?? error}
          </p>
        )}
        {deviating.length === 0 ? null : (
          <div className="note tool-table__deviates" data-tone="caution">
            <p>
              {interpolate(de.tools.deviates, {
                tools: deviating.map(({ tool }) => `T${tool}`).join(', '),
              })}
            </p>
            <TouchButton disabled={!canChange} onClick={() => show('deviations')}>
              {de.tools.compare}
            </TouchButton>
          </div>
        )}
        <div className="table-frame">
          <table>
            <thead>
              <tr>
                <th scope="col">{de.tools.number}</th>
                <th scope="col">{de.tools.type}</th>
                <th scope="col">{de.tools.columns.diameter}</th>
                <th scope="col">{de.tools.columns.length}</th>
                <th scope="col">{de.tools.pocket}</th>
                <th scope="col">{de.tools.comment}</th>
              </tr>
            </thead>
            <tbody>
              {tools.map((entry) => (
                <tr
                  aria-selected={entry === selected}
                  key={entry.tool}
                  onClick={() => setSelectedNumber(entry.tool)}
                >
                  <td>
                    <TouchButton aria-pressed={entry === selected}>T{entry.tool}</TouchButton>
                    <SpindleTag number={entry.tool} tool={status?.tool} />
                  </td>
                  <td>{de.tools.types[entry.type]}</td>
                  <Measure
                    inForce={deviating.find(({ tool }) => tool === entry.tool)?.diameter_mm}
                    value={entry.diameter_mm}
                  />
                  <Measure
                    inForce={deviating.find(({ tool }) => tool === entry.tool)?.length_mm}
                    value={entry.length_mm}
                  />
                  <td>{entry.pocket}</td>
                  <td>{entry.comment}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {table !== null && tools.length === 0 ? <p className="hint">{de.tools.empty}</p> : null}
        </div>
      </Pane>

      <Softkeys>
        <Softkey disabled={!canChange} onPress={() => change('create')} slot={2}>
          {de.tools.create}
        </Softkey>
        <Softkey disabled={!canChange || selected === null} onPress={() => change('edit')} slot={3}>
          {de.tools.edit}
        </Softkey>
        <Softkey
          disabled={!canChange || selected === null}
          onPress={() => change('delete')}
          slot={4}
        >
          {de.tools.delete}
        </Softkey>
        <Softkey disabled={status?.tool === undefined} onPress={() => show('spindle')} slot={5}>
          {de.tools.whatIsInKey}
        </Softkey>
        <Softkey
          disabled={status?.tool === undefined || status.length_reference === undefined}
          onPress={() => show('height')}
          slot={6}
        >
          {de.tools.heightKey}
        </Softkey>
        <Softkey
          detail={measurable?.length === 0 ? de.probing.missing : undefined}
          disabled={!canChange || measurable === null}
          onPress={() => change('measure')}
          slot={7}
        >
          {de.tools.measure}
        </Softkey>
      </Softkeys>

      {open?.kind === 'create' || open?.kind === 'edit' ? (
        <ToolEditor
          at={status?.position?.machine.z}
          entry={open.entry}
          isSaving={saving === open.id}
          key={open.id}
          onCancel={() => close(open)}
          onSave={(entry) => void save(open, entry)}
          problem={problem}
          sendCommand={sendCommand}
          taken={othersThan(open.entry, open)}
          touchOffProblem={touchOffProblem(status)}
        />
      ) : null}
      {open?.kind === 'deviations' && open.table !== null ? (
        <DeviationsDialog
          isSaving={saving === open.id}
          onCancel={() => close(open)}
          onSave={(next) => void saveAll(open, next)}
          problem={problem}
          table={open.table}
        />
      ) : null}
      {open?.kind === 'spindle' && status?.tool !== undefined ? (
        <InSpindleDialog
          canTell={isAllowed(status, 'tool.set_in_spindle')}
          key={open.id}
          onClose={() => close(open)}
          selected={open.entry?.tool ?? null}
          sendCommand={sendCommand}
          tool={status.tool}
        />
      ) : null}
      {open?.kind === 'height' &&
      status?.tool !== undefined &&
      status.length_reference !== undefined ? (
        <LengthReferenceDialog
          at={status.position?.machine.z}
          canSet={isAllowed(status, 'tool.length_reference.set')}
          key={open.id}
          onClose={() => close(open)}
          reference={status.length_reference}
          sendCommand={sendCommand}
          tool={status.tool}
        />
      ) : null}
      {open?.kind === 'delete' && open.entry !== null ? (
        <ConfirmDialog
          confirmLabel={de.tools.deleteConfirm}
          onCancel={() => close(open)}
          onConfirm={() => void remove(open)}
          text={interpolate(de.tools.deleteText, { tool: open.entry.tool })}
          title={de.tools.deleteTitle}
        />
      ) : null}
      {open?.kind !== 'measure' ? null : measurable?.length === 0 ? (
        <LockedDialog
          onClose={() => close(open)}
          reason={de.probing.why.neither}
          title={de.tools.measure}
        />
      ) : (
        <ProbingDialog
          key={open.id}
          kinds={measurable ?? []}
          onClose={() => close(open)}
          onSave={(entry) => saveMeasured(open, entry)}
          question={de.probing.chooseTool}
          sendCommand={sendCommand}
          status={status}
          title={de.tools.measure}
          tools={open.table?.tools ?? []}
        />
      )}
    </section>
  );
}

/**
 * Welches Werkzeug steckt. Seit dem Start der Steuerung hat das vielleicht noch niemand gesagt.
 *
 * SAFETY: LinuxCNC always begins with an empty spindle. So this is what was in it before, and no
 * more than that.
 */
function SpindleTag({ number, tool }: { number: number; tool: StatusData['tool'] }) {
  if (number === tool?.number) return <em>{de.tools.inSpindle}</em>;
  return number === tool?.last_number ? <em data-doubtful>{de.tools.lastInSpindle}</em> : null;
}

/** Ein Maß aus der Tabelle, darunter das, mit dem LinuxCNC rechnet, wenn es ein anderes ist. */
function Measure({ inForce, value }: { inForce: number | undefined; value: number }) {
  const text = formatMillimetres(value);
  const other = inForce === undefined ? text : formatMillimetres(inForce);
  if (other === text) return <td>{text}</td>;
  return (
    <td>
      {text} <mark>{interpolate(de.tools.counts, { value: other })}</mark>
    </td>
  );
}

/** Alle Werkzeuge, die beim Öffnen dieses Dialogs in der Tabelle standen, bis auf dieses eine. */
function othersThan(entry: ToolEntry | null, { table }: Open): ToolEntry[] {
  return table?.tools.filter(({ tool }) => tool !== entry?.tool) ?? [];
}

/** Warum sich aus der Z-Position gerade keine Länge rechnen lässt, `null`, wenn es geht. */
function touchOffProblem(status: StatusData | null): string | null {
  if (status?.length_reference === null) return de.tools.noHeight;
  return isAllowed(status, 'tool.length_from_position') ? null : de.tools.notNow;
}

/** Was sich mit den Tastern dieser Maschine messen lässt, `null`, solange das nicht zu lesen ist. */
function whatToMeasure(status: StatusData | null): readonly ProbingKind[] | null {
  if (status?.probing === undefined) return null;
  const { probe, toolsetter } = status.probing;
  return [
    ...(toolsetter === null ? [] : (['tool_length', 'calibrate_toolsetter'] as const)),
    ...(probe === null ? [] : (['calibrate_length', 'calibrate_tip'] as const)),
  ];
}
