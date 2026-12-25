import { useState } from 'react';

import { isToolEntry, type PendingToolChange } from '../api/protocol';
import type { CommandSender } from '../features/setup/use-continuous-jog';
import { commandReasonText, de, interpolate } from '../i18n/de';
import { formatMillimetres } from '../i18n/format';
import { useReadable } from '../state/press-guard';
import { Dialog } from './dialog';
import { HoldButton } from './hold-button';

interface ToolChangeDialogProps {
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
 * Lässt den Bediener einen Werkzeugwechsel bestätigen. Jeder braucht einen eigenen Dialog, mit
 * `event_id` als `key`. Abgebrochen wird er mit „Stopp“ in der Kopfzeile.
 *
 * SAFETY: With the confirmation spindle and axes start, and a hand may still be at the tool. So it
 * takes a second of holding, and no key does it. Enter used to do so everywhere on the page (B-16).
 */
export function ToolChangeDialog({ pending, sendCommand }: ToolChangeDialogProps) {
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
    <Dialog className="tool-change" closesItself title={de.toolChange.title} tone="action">
      {previous === null ? null : (
        // SAFETY: It looks almost like the one before. Whoever thinks his confirmation did not count
        // confirms the next one unread.
        <p className="note" data-tone="caution">
          {previous === 0
            ? de.toolChange.previousEmpty
            : interpolate(de.toolChange.previous, { tool: previous })}
        </p>
      )}
      <div className="tool-change__task">
        <strong aria-hidden="true">{tool === 0 ? de.toolChange.noTool : `T${tool}`}</strong>
        <p>
          {tool === 0
            ? de.toolChange.emptySpindle
            : interpolate(de.toolChange.instruction, { tool })}
          {details === null ? null : (
            <small>
              {interpolate(de.toolChange.tool, {
                type: de.tools.types[details.type],
                diameter: formatMillimetres(details.diameter_mm),
              })}
            </small>
          )}
        </p>
      </div>
      {/* SAFETY: Before the comment. A long one would push this out of sight on a phone. */}
      <p className="note" data-tone={spindle_at_rest === true ? 'running' : 'danger'} role="status">
        {spindle_at_rest === null
          ? de.toolChange.spindleUnknown
          : spindle_at_rest
            ? de.toolChange.spindleAtRest
            : de.toolChange.spindleTurning}
      </p>
      {details === null ? null : <p>{details.comment}</p>}
      <div className="tool-change__confirm">
        {problem === null || isConfirming ? (
          <p>{de.toolChange.goesOn}</p>
        ) : (
          <p className="note" data-tone="danger" role="alert">
            {problem}
          </p>
        )}
        {isConfirming ? (
          // SAFETY: On a slow line spindle and axes start a moment later. Whoever takes this for a
          // failure reaches in just then.
          <p className="tool-change__confirmed" role="status">
            {de.toolChange.confirmed}
          </p>
        ) : (
          <HoldButton disabled={!isReadable} onHeld={() => void confirm()}>
            {tool === 0 ? de.toolChange.empty : interpolate(de.toolChange.inserted, { tool })}
          </HoldButton>
        )}
        <p>{de.toolChange.abort}</p>
      </div>
    </Dialog>
  );
}
