import { useState } from 'react';

import { isToolEntry, type PendingToolChange } from '../api/protocol';
import type { CommandSender } from '../features/setup/use-continuous-jog';
import { commandReasonText, de, interpolate } from '../i18n/de';
import { formatMillimetres } from '../i18n/format';
import { useReadable } from '../state/press-guard';
import { Dialog } from './dialog';
import { HoldButton } from './hold-button';
import { StopButton } from './stop-button';

interface ToolChangeDialogProps {
  /** Eine MDI-Zeile kann auch wechseln. Dann gibt es kein Programm, das zu stoppen wäre. */
  inProgram: boolean;
  onStop: () => void;
  /** Steht im Status, solange die Maschine wartet. Danach verschwindet der Dialog von selbst. */
  pending: PendingToolChange;
  sendCommand: CommandSender;
}

/** So bald danach gehört ein Wechsel noch zum vorigen. */
const soonMs = 10_000;
let lastConfirmed: { event_id: string; tool: number; at: number } | null = null;

/** Nenne das Werkzeug, das hier eben erst bestätigt wurde, `null`, wenn es länger her ist. */
function justConfirmed(event_id: string): number | null {
  if (lastConfirmed === null || lastConfirmed.event_id === event_id) return null;
  return performance.now() - lastConfirmed.at < soonMs ? lastConfirmed.tool : null;
}

/**
 * Lässt den Bediener einen Werkzeugwechsel bestätigen oder abbrechen. Jeder braucht einen eigenen
 * Dialog, mit `event_id` als `key`.
 *
 * SAFETY: With the confirmation spindle and axes start, and a hand may still be at the tool. So it
 * takes a second of holding, and no key does it. Enter used to do so everywhere on the page, even on
 * „Programm stoppen“ (B-16).
 */
export function ToolChangeDialog({
  inProgram,
  onStop,
  pending,
  sendCommand,
}: ToolChangeDialogProps) {
  const { event_id, spindle_at_rest } = pending;
  const tool = pending.tool.tool;
  /** Ob eine Bestätigung unterwegs ist. So lange geht es kein zweites Mal. */
  const [isConfirming, setConfirming] = useState(false);
  /** Warum die letzte nicht galt. */
  const [problem, setProblem] = useState<string | null>(null);
  const [previous] = useState(() => justConfirmed(event_id));
  // SAFETY: Two tool changes may follow each other within half a second, at the same place. A press
  // never passes over to the next one, because for that one the button is disabled at first. And the
  // dialog appears by itself, below a hand that was reaching for something else.
  const isReadable = useReadable();

  const confirm = async () => {
    setConfirming(true);
    // Schon jetzt: Der nächste Wechsel kann vor der Antwort da sein.
    lastConfirmed = { event_id, tool, at: performance.now() };
    try {
      const response = await sendCommand('tool_change.confirm', { event_id, tool });
      if (response.status === 'accepted') return;
      lastConfirmed = null;
      setProblem(response.message ?? commandReasonText(response.reason));
    } catch {
      // Wartet die Maschine nach dem Wiederverbinden noch, steht der Wechsel wieder im Status.
      setProblem(de.localErrors.connectionLost);
    }
    setConfirming(false);
  };
  // Ohne Eintrag aus der Tabelle steht nur die 0 da: Die Spindel soll leer werden.
  const details = isToolEntry(pending.tool) ? pending.tool : null;

  return (
    <Dialog className="tool-change-dialog" closesItself label={de.toolChange.title}>
      <h2>{de.toolChange.title}</h2>
      {previous === null ? null : (
        // SAFETY: It looks almost like the one before. Whoever thinks his confirmation did not count
        // confirms the next one unread.
        <p className="tool-change-dialog__previous">
          {previous === 0
            ? de.toolChange.previousEmpty
            : interpolate(de.toolChange.previous, { tool: previous })}
        </p>
      )}
      <p className="tool-change-dialog__task">
        {tool === 0 ? de.toolChange.emptySpindle : interpolate(de.toolChange.instruction, { tool })}
      </p>
      {details === null ? null : (
        <p className="tool-change-dialog__tool">
          {interpolate(de.toolChange.tool, {
            type: de.tools.types[details.type],
            diameter: formatMillimetres(details.diameter_mm),
          })}
          <br />
          {details.comment}
        </p>
      )}
      <p
        className={
          spindle_at_rest === true ? 'tool-change-dialog__at-rest' : 'tool-change-dialog__caution'
        }
        role="status"
      >
        {spindle_at_rest === null
          ? de.toolChange.spindleUnknown
          : spindle_at_rest
            ? de.toolChange.spindleAtRest
            : de.toolChange.spindleTurning}
      </p>
      <div className="confirm-dialog__actions">
        {problem === null || isConfirming ? (
          <p className="tool-change-dialog__consequence">{de.toolChange.goesOn}</p>
        ) : (
          <p className="tool-change-dialog__consequence tool-change-dialog__problem" role="alert">
            {problem}
          </p>
        )}
        {/* SAFETY: Stopping never waits for the answer to the confirmation. */}
        <StopButton onStop={onStop}>
          {inProgram ? de.toolChange.stop : de.toolChange.stopLine}
        </StopButton>
        {isConfirming ? (
          // SAFETY: On a slow line spindle and axes start a moment later. Whoever takes this for a
          // failure reaches in just then.
          <p className="tool-change-dialog__confirmed" role="status">
            {de.toolChange.confirmed}
          </p>
        ) : (
          <HoldButton disabled={!isReadable} onHeld={() => void confirm()}>
            {tool === 0 ? de.toolChange.empty : interpolate(de.toolChange.inserted, { tool })}
          </HoldButton>
        )}
      </div>
    </Dialog>
  );
}
