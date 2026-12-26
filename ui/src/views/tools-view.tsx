import { useRef, useState } from 'react';

import { axes, type StatusData, type ToolEntry } from '../api/protocol';
import { ConfirmDialog } from '../components/confirm-dialog';
import { LockedDialog } from '../components/locked-dialog';
import { Pane } from '../components/pane';
import { ProbeDialog } from '../components/probe-dialog';
import { Softkey, Softkeys } from '../components/softkeys';
import { TouchButton } from '../components/touch-button';
import type { CommandSender } from '../features/setup/use-continuous-jog';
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

type Open = 'create' | 'edit' | 'delete' | 'measure' | null;

/** Die Werkzeugtabelle, so wie der Service sie führt. */
export function ToolsView({ messages, sendCommand, status, toolTable }: ToolsViewProps) {
  const { error, replace, table } = toolTable;
  const [selectedNumber, setSelectedNumber] = useState<number | null>(null);
  const [open, setOpen] = useState<Open>(null);
  /** Warum die letzte Änderung nicht ging. Ein neuer Dialog weiß davon nichts. */
  const [problem, setProblem] = useState<string | null>(null);
  /** Zählt die Dialoge. Was erst nach einer Weile fertig wird, gilt nur für seinen eigenen. */
  const dialogs = useRef(0);
  const show = (dialog: Open) => {
    dialogs.current += 1;
    setProblem(null);
    setOpen(dialog);
  };
  const tools = table?.tools ?? [];
  const selected = tools.find(({ tool }) => tool === selectedNumber) ?? null;
  const activeNumber = status?.tool?.number;
  // SAFETY: Each change replaces the whole table. Without the present one it would delete it.
  const canChange = table !== null && isAllowed(status, 'tool.table.update');
  const whyNotMeasuring = measuringProblem(status);

  const save = async (entry: ToolEntry) => {
    const others = tools.filter(({ tool }) => open !== 'edit' || tool !== selected?.tool);
    const own = dialogs.current;
    const why = await replace([...others, entry]);
    // SAFETY: On a slow line somebody was typing the length of T2 when T1 was saved, and lost it.
    if (own !== dialogs.current) return;
    if (why !== null) return setProblem(why);
    setSelectedNumber(entry.tool);
    show(null);
  };
  const remove = async (doomed: ToolEntry) => {
    show(null);
    const own = dialogs.current;
    const why = await replace(tools.filter(({ tool }) => tool !== doomed.tool));
    if (own === dialogs.current) setProblem(why);
  };

  return (
    <section aria-label={de.navigation.tools} className="tools-view">
      <Pane aside={<span>{de.tools.unit}</span>} className="tool-table" title={de.tools.title}>
        {open !== null || (problem ?? error) === null ? null : (
          <p className="note" data-tone="danger" role="alert">
            {problem ?? error}
          </p>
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
                    {entry.tool === activeNumber ? <em>{de.tools.inSpindle}</em> : null}
                  </td>
                  <td>{de.tools.types[entry.type]}</td>
                  <td>{formatMillimetres(entry.diameter_mm)}</td>
                  <td>{formatMillimetres(entry.length_mm)}</td>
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
        <Softkey
          detail={whyNotMeasuring === null ? undefined : de.locked.short}
          disabled={status === null}
          onPress={() => show('measure')}
          slot={6}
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
          taken={tools.filter((tool) => open !== 'edit' || tool !== selected)}
          touchOffProblem={touchOffProblem(status)}
          workZ={status?.position?.work.z}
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
 * Warum die jetzige Höhe gerade keine Länge ist, `null`, wenn sie es ist.
 *
 * SAFETY: With G43 in force the length of the old tool is already subtracted from it. The table got
 * almost 0 for a tool of 60 mm, and the next one would have gone 60 mm too deep. A shift that some
 * program has left behind (G52, G92) is in it as well.
 */
function touchOffProblem(status: StatusData | null): string | null {
  if (status?.position === undefined || status.tool === undefined || status.homed === undefined) {
    return de.tools.touchOffUnknown;
  }
  if (!axes.every((axis) => status.homed?.[axis])) return de.commandReasons.not_homed;
  if (status.position.shifted) return de.tools.touchOffShifted;
  return status.tool.length_offset_active ? de.tools.touchOffCorrected : null;
}

/** Warum sich die Länge gerade nicht messen lässt, `null`, wenn es geht. */
function measuringProblem(status: StatusData | null): string | null {
  if (isFunctionUnavailable(status, 'probe')) return de.tools.measureLengthUnavailable;
  if (status?.io?.probe_configured === false) return de.probe.noInput;
  if (status?.io?.toolsetter_configured !== true) return de.probe.noToolsetter;
  return null;
}
