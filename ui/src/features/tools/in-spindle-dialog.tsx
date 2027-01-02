import { useState } from 'react';

import type { StatusFields } from '../../api/protocol';
import { Choice } from '../../components/choice';
import { ConfirmDialog } from '../../components/confirm-dialog';
import { DialogNote } from '../../components/dialog-note';
import { de, interpolate, rejectionText } from '../../i18n/de';
import type { CommandSender } from '../setup/use-continuous-jog';

interface InSpindleDialogProps {
  /** `false`, sobald es laut Status gerade nicht geht. */
  canTell: boolean;
  onClose: () => void;
  /** In der Tabelle ausgewählt, `null`, wenn keines. */
  selected: number | null;
  sendCommand: CommandSender;
  tool: StatusFields['tool'];
}

/**
 * Lässt sagen, was wirklich in der Spindel steckt. LinuxCNC rechnet danach mit Nummer und Länge.
 *
 * SAFETY: Nothing is chosen beforehand. Whoever only confirms has not looked.
 */
export function InSpindleDialog({
  canTell,
  onClose,
  selected,
  sendCommand,
  tool,
}: InSpindleDialogProps) {
  const [chosen, setChosen] = useState<number>();
  const [problem, setProblem] = useState<string | null>(null);
  const [isUnderway, setUnderway] = useState(false);
  // SAFETY: They stay as they were when the dialog opened. Another window said „nothing“, T2 vanished
  // from the screen, and „So ist es“ still named the T2 that had been chosen before.
  const [options] = useState(() => candidates(tool, selected));
  const tell = async () => {
    setUnderway(true);
    setProblem(null);
    try {
      const response = await sendCommand('tool.set_in_spindle', { tool: chosen });
      if (response.status === 'accepted') return onClose();
      setProblem(rejectionText(response));
    } catch {
      setProblem(de.localErrors.connectionLost);
    }
    setUnderway(false);
  };
  return (
    <ConfirmDialog
      canConfirm={canTell && !isUnderway && chosen !== undefined}
      confirmLabel={de.tools.tell}
      content={String(chosen)}
      onCancel={onClose}
      onConfirm={() => void tell()}
      text={beliefText(tool)}
      title={de.tools.whatIsIn}
    >
      <Choice
        className="choice--many"
        label={de.tools.lookedUp}
        onChoose={setChosen}
        options={options.map((number) => [number, nameOf(number)])}
        showsLabel
        value={chosen}
      />
      <p className="hint">{canTell || isUnderway ? de.tools.otherTool : de.tools.notNow}</p>
      {problem === null ? null : <DialogNote tone="danger">{problem}</DialogNote>}
    </ConfirmDialog>
  );
}

function nameOf(number: number): string {
  return number === 0 ? de.tools.spindleEmpty : `T${number}`;
}

/** Was davon in Frage kommt: das ausgewählte, das vermutete, die vom abgebrochenen Wechsel, keines. */
function candidates(tool: StatusFields['tool'], selected: number | null): number[] {
  const numbers = [selected, tool.number, tool.last_number, ...tool.doubtful_numbers];
  return [...new Set(numbers.filter((number) => number !== null && number > 0)), 0] as number[];
}

/** Womit die Steuerung gerade rechnet, und warum das vielleicht nicht stimmt. */
function beliefText(tool: StatusFields['tool']): string {
  const { confirmed, doubtful_numbers, last_number, number } = tool;
  const believed = number === 0 ? de.tools.believedEmpty : de.tools.believed;
  if (doubtful_numbers.length > 0) {
    return `${interpolate(believed, { tool: number })} ${de.tools.changeAborted}`;
  }
  if (confirmed) return interpolate(believed, { tool: number });
  if (last_number === null || last_number === 0) return de.tools.neverTold;
  return interpolate(de.tools.toldBefore, { tool: last_number });
}
