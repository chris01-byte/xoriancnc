import { useRef, useState } from 'react';

import type { StatusData, ToolEntry, ToolTable } from '../api/protocol';
import { ConfirmDialog } from '../components/confirm-dialog';
import { LockedDialog } from '../components/locked-dialog';
import { Pane } from '../components/pane';
import { ProbeDialog } from '../components/probe-dialog';
import { Softkey, Softkeys } from '../components/softkeys';
import { TouchButton } from '../components/touch-button';
import type { CommandSender } from '../features/setup/use-continuous-jog';
import { DeviationsDialog } from '../features/tools/deviations-dialog';
import { InSpindleDialog } from '../features/tools/in-spindle-dialog';
import { LengthReferenceDialog } from '../features/tools/length-reference-dialog';
import { ToolEditor } from '../features/tools/tool-editor';
import { de, interpolate } from '../i18n/de';
import { formatMillimetres } from '../i18n/format';
import { isAllowed, isFunctionUnavailable } from '../state/action-availability';
import type { Message } from '../state/machine-store';
import type { ToolTableState } from '../state/use-tool-table';

interface ToolsViewProps {
  messages: readonly Message[];
  sendCommand: CommandSender;
  status: StatusData | null;
  toolTable: ToolTableState;
}

type Open = 'create' | 'edit' | 'delete' | 'measure' | 'deviations' | 'spindle' | 'height' | null;

/** Die Werkzeugtabelle, so wie der Service sie führt. */
export function ToolsView({ messages, sendCommand, status, toolTable }: ToolsViewProps) {
  const { error, replace, table } = toolTable;
  const [selectedNumber, setSelectedNumber] = useState<number | null>(null);
  const [open, setOpen] = useState<Open>(null);
  /**
   * Die Tabelle beim Öffnen des Dialogs.
   *
   * SAFETY: Each change replaces the whole table, and is based on what the operator had seen. If it
   * has changed since, the service refuses it (B-95).
   */
  const [seen, setSeen] = useState<ToolTable | null>(null);
  /** Warum die letzte Änderung nicht ging. Ein neuer Dialog weiß davon nichts. */
  const [problem, setProblem] = useState<string | null>(null);
  /** Zählt die Dialoge. Was erst nach einer Weile fertig wird, gilt nur für seinen eigenen. */
  const dialogs = useRef(0);
  const show = (dialog: Open) => {
    dialogs.current += 1;
    setProblem(null);
    setSeen(table);
    setOpen(dialog);
  };
  const tools = table?.tools ?? [];
  const selected = tools.find(({ tool }) => tool === selectedNumber) ?? null;
  const deviating = table?.deviations ?? [];
  // SAFETY: Without the present one a change would delete all the others.
  const canChange = table !== null && isAllowed(status, 'tool.table.update');
  const whyNotMeasuring = measuringProblem(status);

  /** Speichere die ganze Tabelle. Zurück kommt, ob dieser Dialog damit fertig ist. */
  const saveAll = async (next: readonly ToolEntry[]): Promise<boolean> => {
    const own = dialogs.current;
    const why = seen === null ? de.tools.updateError : await replace(next, seen);
    // SAFETY: On a slow line somebody was typing the length of T2 when T1 was saved, and lost it.
    if (own !== dialogs.current) return false;
    setProblem(why);
    if (why === null) show(null);
    return why === null;
  };
  const save = async (entry: ToolEntry) => {
    const others = seen?.tools.filter(({ tool }) => open !== 'edit' || tool !== selected?.tool);
    if (await saveAll([...(others ?? []), entry])) setSelectedNumber(entry.tool);
  };
  const remove = async (doomed: ToolEntry) => {
    const rest = seen?.tools.filter(({ tool }) => tool !== doomed.tool) ?? [];
    setOpen(null);
    await saveAll(rest);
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
        <Softkey disabled={!canChange} onPress={() => show('create')} slot={2}>
          {de.tools.create}
        </Softkey>
        <Softkey disabled={!canChange || selected === null} onPress={() => show('edit')} slot={3}>
          {de.tools.edit}
        </Softkey>
        <Softkey disabled={!canChange || selected === null} onPress={() => show('delete')} slot={4}>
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
          detail={whyNotMeasuring === null ? undefined : de.locked.short}
          disabled={status === null}
          onPress={() => show('measure')}
          slot={7}
        >
          {de.tools.measureLength}
        </Softkey>
      </Softkeys>

      {open === 'create' || (open === 'edit' && selected !== null) ? (
        <ToolEditor
          entry={open === 'edit' ? selected : null}
          onCancel={() => show(null)}
          onSave={(entry) => void save(entry)}
          problem={problem}
          sendCommand={sendCommand}
          taken={tools.filter((tool) => open !== 'edit' || tool !== selected)}
          touchOffProblem={touchOffProblem(status)}
        />
      ) : null}
      {open === 'deviations' && seen !== null ? (
        <DeviationsDialog
          onCancel={() => show(null)}
          onSave={(next) => void saveAll(next)}
          problem={problem}
          table={seen}
        />
      ) : null}
      {open === 'spindle' && status?.tool !== undefined ? (
        <InSpindleDialog
          canTell={isAllowed(status, 'tool.set_in_spindle')}
          onClose={() => show(null)}
          selected={selected?.tool ?? null}
          sendCommand={sendCommand}
          tool={status.tool}
        />
      ) : null}
      {open === 'height' && status?.tool !== undefined && status.length_reference !== undefined ? (
        <LengthReferenceDialog
          canSet={isAllowed(status, 'tool.length_reference.set')}
          onClose={() => show(null)}
          reference={status.length_reference}
          sendCommand={sendCommand}
          tool={status.tool}
        />
      ) : null}
      {open === 'delete' && selected !== null ? (
        <ConfirmDialog
          confirmLabel={de.tools.deleteConfirm}
          onCancel={() => show(null)}
          onConfirm={() => void remove(selected)}
          text={interpolate(de.tools.deleteText, { tool: selected.tool })}
          title={de.tools.deleteTitle}
        />
      ) : null}
      {open !== 'measure' ? null : whyNotMeasuring === null ? (
        <ProbeDialog
          kind="tool_length"
          messages={messages}
          onClose={() => show(null)}
          sendCommand={sendCommand}
          status={status}
          tools={tools}
        />
      ) : (
        <LockedDialog
          onClose={() => show(null)}
          reason={whyNotMeasuring}
          title={de.tools.measureLength}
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

/** Warum sich aus der Z-Position gerade keine Länge rechnen lässt, `null`, wenn es geht. */
function touchOffProblem(status: StatusData | null): string | null {
  if (status?.length_reference === null) return de.tools.noHeight;
  return isAllowed(status, 'tool.length_from_position') ? null : de.tools.touchOffNotNow;
}

/** Warum sich die Länge gerade nicht messen lässt, `null`, wenn es geht. */
function measuringProblem(status: StatusData | null): string | null {
  if (isFunctionUnavailable(status, 'probe')) return de.tools.measureLengthUnavailable;
  if (status?.io?.probe_configured === false) return de.probe.noInput;
  if (status?.io?.toolsetter_configured !== true) return de.probe.noToolsetter;
  return null;
}
