import { useState } from 'react';

import type { StatusFields } from '../../api/protocol';
import { ConfirmDialog } from '../../components/confirm-dialog';
import { DialogNote } from '../../components/dialog-note';
import { de, interpolate, rejectionText } from '../../i18n/de';
import { useStandingStill } from '../../state/use-standing-still';
import type { CommandSender } from '../setup/use-continuous-jog';
import { referenceText } from './reference-text';

interface LengthReferenceDialogProps {
  /** Dort steht Z, in Maschinenkoordinaten. `undefined`, solange das nicht zu lesen ist. */
  at: number | undefined;
  /** `false`, sobald es laut Status gerade nicht geht. */
  canSet: boolean;
  onClose: () => void;
  reference: StatusFields['length_reference'];
  sendCommand: CommandSender;
  tool: StatusFields['tool'];
}

/** Merkt sich die Höhe, in der die leere Spindel oder ein Werkzeug einen festen Punkt berührt. */
export function LengthReferenceDialog({
  at,
  canSet,
  onClose,
  reference,
  sendCommand,
  tool,
}: LengthReferenceDialogProps) {
  const [problem, setProblem] = useState<string | null>(null);
  const [isUnderway, setUnderway] = useState(false);
  const here = useStandingStill(at);
  // SAFETY: The length of a forgotten tool would be in every length measured afterwards.
  const isKnown = tool.confirmed && tool.doubtful_numbers.length === 0;
  const { number } = tool;
  const set = async () => {
    setUnderway(true);
    setProblem(null);
    try {
      const response = await sendCommand('tool.length_reference.set', { tool: number });
      if (response.status === 'accepted') return onClose();
      setProblem(rejectionText(response));
    } catch {
      setProblem(de.localErrors.connectionLost);
    }
    setUnderway(false);
  };
  const touches = number === 0 ? de.tools.touchesEmpty : de.tools.touches;
  const text = isKnown ? interpolate(touches, { tool: number }) : de.tools.tellFirst;
  return (
    <ConfirmDialog
      canConfirm={canSet && isKnown && !isUnderway}
      confirmLabel={de.tools.rememberHeight}
      content={`${text} ${here.at}`}
      onCancel={onClose}
      onConfirm={() => void set()}
      text={text}
      title={de.tools.heightTitle}
    >
      {here.hasMoved ? (
        <DialogNote key={here.at} tone="caution">
          {de.tools.heightMoved}
        </DialogNote>
      ) : null}
      <p>{canSet || isUnderway ? de.tools.heightText : de.tools.notNow}</p>
      <p className="hint">
        {reference === null
          ? de.tools.noHeight
          : interpolate(de.tools.heightNow, { reference: referenceText(reference) })}
      </p>
      {problem === null ? null : <DialogNote tone="danger">{problem}</DialogNote>}
    </ConfirmDialog>
  );
}
