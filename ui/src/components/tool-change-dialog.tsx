import { useState } from 'react';

import { isToolEntry, type PendingToolChange } from '../api/protocol';
import type { CommandSender } from '../features/setup/use-continuous-jog';
import { de, interpolate } from '../i18n/de';
import { useSettled } from '../state/press-guard';
import { Dialog } from './dialog';
import { StopButton } from './stop-button';
import { TouchButton } from './touch-button';

interface ToolChangeDialogProps {
  onStop: () => void;
  /** Steht im Status, solange die Maschine wartet. Danach verschwindet der Dialog von selbst. */
  pending: PendingToolChange;
  sendCommand: CommandSender;
}

/**
 * Lässt den Bediener einen Werkzeugwechsel bestätigen oder das Programm stoppen.
 *
 * SAFETY: No key confirms it. Enter used to do so everywhere on the page, even on „Programm
 * stoppen“ (B-16), and axes and spindle started while a hand was at the tool.
 */
export function ToolChangeDialog({ onStop, pending, sendCommand }: ToolChangeDialogProps) {
  /** Diese Anforderung ist bestätigt. Bis der Status das zeigt, geht es kein zweites Mal. */
  const [confirmed, setConfirmed] = useState<string | null>(null);
  // SAFETY: Two tool changes may follow each other within half a second, at the same place. And the
  // dialog appears by itself, below a hand that was reaching for something else.
  const isSettled = useSettled(pending.event_id, 'surpriseMs');

  const confirm = async () => {
    setConfirmed(pending.event_id);
    try {
      const response = await sendCommand('event.ack', { event_id: pending.event_id });
      if (response.status === 'rejected') setConfirmed(null);
    } catch {
      // Wartet die Maschine nach dem Wiederverbinden noch, steht der Wechsel wieder im Status.
      setConfirmed(null);
    }
  };
  // Ohne Eintrag aus der Tabelle steht nur die 0 da: Die Spindel soll leer werden.
  const details = isToolEntry(pending.tool) ? pending.tool : null;

  return (
    <Dialog content={pending.event_id} label={de.toolChange.title}>
      <h2>{de.toolChange.title}</h2>
      {details === null ? (
        <p>{de.toolChange.emptySpindle}</p>
      ) : (
        <>
          <p>{interpolate(de.toolChange.instruction, { tool: details.tool })}</p>
          <dl className="tool-change-dialog__facts">
            <div>
              <dt>{de.tools.type}</dt>
              <dd>{de.tools.types[details.type]}</dd>
            </div>
            <div>
              <dt>{de.tools.comment}</dt>
              <dd>{details.comment || de.common.unknown}</dd>
            </div>
          </dl>
        </>
      )}
      <div className="confirm-dialog__actions">
        {/* SAFETY: Stopping never waits for the answer to the confirmation. */}
        <StopButton onStop={onStop}>{de.toolChange.stop}</StopButton>
        <TouchButton
          disabled={confirmed === pending.event_id || !isSettled}
          onClick={() => void confirm()}
          tone="primary"
        >
          {details === null ? de.toolChange.continueEmpty : de.toolChange.continue}
        </TouchButton>
      </div>
    </Dialog>
  );
}
