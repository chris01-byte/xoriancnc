import { useCallback, useEffect, useState } from 'react';

import type { StatusData, ToolEntry, ToolTable, ToolType } from '../api/protocol';
import { isToolEntry, toolTypes } from '../api/protocol';
import { ConfirmDialog } from '../components/confirm-dialog';
import { Dialog } from '../components/dialog';
import { ProbeDialog } from '../components/probe-dialog';
import { TouchButton } from '../components/touch-button';
import type { CommandSender } from '../features/setup/use-continuous-jog';
import { commandReasonText, de, interpolate } from '../i18n/de';
import { isAllowed, isFunctionUnavailable } from '../state/action-availability';
import type { Message } from '../state/machine-store';

interface ToolsViewProps {
  isOnline: boolean;
  messages: readonly Message[];
  sendCommand: CommandSender;
  status: StatusData | null;
}

/** Bearbeitet ausschließlich die revisionsnummerierte, service-geführte Werkzeugtabelle. */
export function ToolsView({ isOnline, messages, sendCommand, status }: ToolsViewProps) {
  const [table, setTable] = useState<ToolTable | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [editing, setEditing] = useState<ToolEntry | null | undefined>(undefined);
  const [deleting, setDeleting] = useState<ToolEntry | null>(null);
  /** Die Position beim Öffnen der Rückfrage. Bestätigt wird genau, was dort steht. */
  const [touchOff, setTouchOff] = useState<{ apply: (value: number) => void; z: number } | null>(
    null,
  );
  const [measuringLength, setMeasuringLength] = useState(false);
  // Eine andere Prüfsumme heißt: Ein anderes Gerät oder ein Profilwechsel hat die Tabelle ersetzt.
  const checksum = status?.tool_table_checksum ?? null;
  const workZ = status?.position?.work.z;

  const refresh = useCallback(async () => {
    try {
      const response = await sendCommand('tool.table.get', {});
      if (response.status === 'rejected' || !isToolTable(response.data)) {
        setError(
          response.status === 'rejected' ? commandReasonText(response.reason) : de.tools.loadError,
        );
        return;
      }
      setTable(response.data);
      setError(null);
    } catch {
      setError(de.tools.loadError);
    }
  }, [sendCommand]);

  useEffect(() => {
    // Ohne Verbindung käme nichts. Steht sie wieder, kann die Tabelle eine andere sein.
    if (!isOnline) return undefined;
    const timer = window.setTimeout(() => void refresh(), 0);
    return () => window.clearTimeout(timer);
  }, [refresh, checksum, isOnline]);

  const save = useCallback(
    async (nextEntry: ToolEntry) => {
      // SAFETY: The command replaces the whole table. Without the present one it would delete it.
      if (table === null) return;
      try {
        const withoutEdited = table.tools.filter((entry) => entry.tool !== editing?.tool);
        const response = await sendCommand('tool.table.update', {
          tools: [...withoutEdited, nextEntry],
        });
        if (response.status === 'accepted' && isToolTable(response.data)) {
          setTable(response.data);
          setEditing(undefined);
          setError(null);
          return;
        }
        setError(
          response.status === 'rejected'
            ? commandReasonText(response.reason)
            : de.tools.updateError,
        );
      } catch {
        setError(de.tools.updateError);
      }
    },
    [editing, sendCommand, table],
  );

  const remove = useCallback(async () => {
    if (deleting === null || table === null) return;
    try {
      const response = await sendCommand('tool.table.update', {
        tools: table.tools.filter((entry) => entry.tool !== deleting.tool),
      });
      if (response.status === 'accepted' && isToolTable(response.data)) {
        setTable(response.data);
        setDeleting(null);
        setError(null);
        return;
      }
      setError(
        response.status === 'rejected' ? commandReasonText(response.reason) : de.tools.updateError,
      );
    } catch {
      setError(de.tools.updateError);
    }
  }, [deleting, sendCommand, table]);

  const activeTool = status?.tool?.number;
  const updateAllowed = table !== null && isAllowed(status, 'tool.table.update');
  const io = status?.io;
  const toolsetterAvailable = io?.toolsetter_configured === true;
  const probeLocked = isFunctionUnavailable(status, 'probe');
  return (
    <section aria-label={de.tools.title} className="tools-view">
      <div className="section-heading">
        <div>
          <h1>{de.tools.title}</h1>
          <p className="tools-view__active">
            {interpolate(de.tools.active, { tool: activeTool ?? de.common.unknown })}
          </p>
        </div>
        <div className="power-controls">
          {toolsetterAvailable ? (
            <TouchButton
              disabled={!updateAllowed || probeLocked || (table?.tools.length ?? 0) === 0}
              onClick={() => setMeasuringLength(true)}
              tone="primary"
            >
              {de.tools.measureLength}
            </TouchButton>
          ) : null}
          <TouchButton disabled={!updateAllowed} onClick={() => setEditing(null)} tone="primary">
            {de.tools.create}
          </TouchButton>
        </div>
      </div>
      {error !== null ? <p className="view-error">{error}</p> : null}
      {toolsetterAvailable && probeLocked ? (
        <p className="function-locked">{de.tools.measureLengthUnavailable}</p>
      ) : null}
      {io !== undefined && !toolsetterAvailable ? (
        <p className="view-status">
          {io.probe_configured ? de.tools.toolsetterMissing : de.probe.noInput}
        </p>
      ) : null}
      <div className="tools-table-wrapper">
        <table className="tools-table">
          <thead>
            <tr>
              <th scope="col">{de.tools.number}</th>
              <th scope="col">{de.tools.pocket}</th>
              <th scope="col">{de.tools.type}</th>
              <th scope="col">{de.tools.length}</th>
              <th scope="col">{de.tools.diameter}</th>
              <th scope="col">{de.tools.comment}</th>
              <th scope="col" />
            </tr>
          </thead>
          <tbody>
            {table?.tools.map((entry) => (
              <tr
                className={entry.tool === activeTool ? 'tools-table__active' : undefined}
                key={entry.tool}
              >
                <td>T{entry.tool}</td>
                <td>{entry.pocket}</td>
                <td>{de.tools.types[entry.type]}</td>
                <td>{formatMillimeters(entry.length_mm)}</td>
                <td>{formatMillimeters(entry.diameter_mm)}</td>
                <td>{entry.comment || de.common.unknown}</td>
                <td className="tools-table__actions">
                  <TouchButton disabled={!updateAllowed} onClick={() => setEditing(entry)}>
                    {de.tools.edit}
                  </TouchButton>
                  <TouchButton
                    disabled={!updateAllowed}
                    onClick={() => setDeleting(entry)}
                    tone="danger"
                  >
                    {de.tools.delete}
                  </TouchButton>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {table !== null && table.tools.length === 0 ? (
          <p className="view-status">{de.tools.empty}</p>
        ) : null}
      </div>
      {editing !== undefined ? (
        <ToolEditor
          canTouchOff={workZ !== undefined}
          entry={editing}
          onCancel={() => setEditing(undefined)}
          onRequestTouchOff={(apply) => {
            if (workZ !== undefined) setTouchOff({ apply, z: workZ });
          }}
          onSave={(entry) => void save(entry)}
        />
      ) : null}
      {deleting !== null ? (
        <ConfirmDialog
          confirmLabel={de.tools.deleteConfirm}
          onCancel={() => setDeleting(null)}
          onConfirm={() => void remove()}
          text={interpolate(de.tools.deleteText, { tool: deleting.tool })}
          title={de.tools.deleteTitle}
        />
      ) : null}
      {/* SAFETY: Without a known position there is no length to take, least of all 0. */}
      {touchOff !== null && workZ !== undefined ? (
        <ConfirmDialog
          confirmLabel={de.tools.touchOffConfirm}
          onCancel={() => setTouchOff(null)}
          onConfirm={() => {
            touchOff.apply(touchOff.z);
            setTouchOff(null);
          }}
          text={interpolate(de.tools.touchOffText, { z: formatMillimeters(touchOff.z) })}
          title={de.tools.touchOffTitle}
        />
      ) : null}
      {measuringLength ? (
        <ProbeDialog
          kind="tool_length"
          messages={messages}
          onClose={() => setMeasuringLength(false)}
          sendCommand={sendCommand}
          status={status}
          tools={table?.tools ?? []}
        />
      ) : null}
    </section>
  );
}

interface ToolEditorProps {
  canTouchOff: boolean;
  entry: ToolEntry | null;
  onCancel: () => void;
  onRequestTouchOff: (apply: (value: number) => void) => void;
  onSave: (entry: ToolEntry) => void;
}

function ToolEditor({ canTouchOff, entry, onCancel, onRequestTouchOff, onSave }: ToolEditorProps) {
  const [draft, setDraft] = useState<ToolDraft>(() => toDraft(entry));
  const [invalid, setInvalid] = useState(false);
  const isEdit = entry !== null;
  const update = <Key extends keyof ToolDraft>(key: Key, value: ToolDraft[Key]) => {
    setDraft((current) => ({ ...current, [key]: value }));
  };
  const submit = (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const parsed = parseDraft(draft);
    if (parsed === null) {
      setInvalid(true);
      return;
    }
    setInvalid(false);
    onSave(parsed);
  };

  return (
    <Dialog label={de.tools.title}>
      <form className="tool-editor" onSubmit={submit}>
        <h2>{isEdit ? de.tools.editTitle : de.tools.createTitle}</h2>
        <label>
          <span>{de.tools.number}</span>
          <input
            inputMode="numeric"
            onChange={(event) => update('tool', event.currentTarget.value)}
            required
            value={draft.tool}
          />
        </label>
        <label>
          <span>{de.tools.pocket}</span>
          <input
            inputMode="numeric"
            onChange={(event) => update('pocket', event.currentTarget.value)}
            required
            value={draft.pocket}
          />
        </label>
        <label>
          <span>{de.tools.type}</span>
          <select
            onChange={(event) => update('type', event.currentTarget.value as ToolType)}
            value={draft.type}
          >
            {toolTypes.map((type) => (
              <option key={type} value={type}>
                {de.tools.types[type]}
              </option>
            ))}
          </select>
        </label>
        <label>
          <span>{de.tools.length}</span>
          <input
            inputMode="decimal"
            onChange={(event) => update('length_mm', event.currentTarget.value)}
            required
            value={draft.length_mm}
          />
        </label>
        <TouchButton
          disabled={!canTouchOff}
          onClick={() => onRequestTouchOff((value) => update('length_mm', String(value)))}
        >
          {de.tools.touchOff}
        </TouchButton>
        <label>
          <span>{de.tools.diameter}</span>
          <input
            inputMode="decimal"
            onChange={(event) => update('diameter_mm', event.currentTarget.value)}
            required
            value={draft.diameter_mm}
          />
        </label>
        <label>
          <span>{de.tools.comment}</span>
          <input
            maxLength={120}
            onChange={(event) => update('comment', event.currentTarget.value)}
            value={draft.comment}
          />
        </label>
        {invalid ? <p className="view-error">{de.tools.invalid}</p> : null}
        <div className="confirm-dialog__actions">
          <TouchButton onClick={onCancel}>{de.setup.cancel}</TouchButton>
          <TouchButton tone="primary" type="submit">
            {de.tools.save}
          </TouchButton>
        </div>
      </form>
    </Dialog>
  );
}

interface ToolDraft {
  tool: string;
  pocket: string;
  type: ToolType;
  length_mm: string;
  diameter_mm: string;
  comment: string;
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

function parseDraft(draft: ToolDraft): ToolEntry | null {
  const tool = Number(draft.tool);
  const pocket = Number(draft.pocket);
  const length = Number(draft.length_mm.replace(',', '.'));
  const diameter = Number(draft.diameter_mm.replace(',', '.'));
  if (
    !Number.isInteger(tool) ||
    !Number.isInteger(pocket) ||
    tool < 1 ||
    tool > 9999 ||
    pocket < 1 ||
    pocket > 9999 ||
    !Number.isFinite(length) ||
    length < -1000 ||
    length > 1000 ||
    !Number.isFinite(diameter) ||
    diameter <= 0 ||
    diameter > 500 ||
    draft.comment.length > 120 ||
    draft.comment.includes('\r') ||
    draft.comment.includes('\n') ||
    draft.comment.includes('\u0000')
  ) {
    return null;
  }
  return {
    tool,
    pocket,
    type: draft.type,
    length_mm: length,
    diameter_mm: diameter,
    comment: draft.comment,
  };
}

function isToolTable(value: unknown): value is ToolTable {
  if (typeof value !== 'object' || value === null || Array.isArray(value)) return false;
  const document = value as Record<string, unknown>;
  return (
    Number.isInteger(document.revision) &&
    (document.revision as number) >= 0 &&
    Array.isArray(document.tools) &&
    document.tools.every(isToolEntry)
  );
}

function formatMillimeters(value: number): string {
  return new Intl.NumberFormat('de-DE', { maximumFractionDigits: 3 }).format(value);
}
