import { useState } from 'react';

import type { StatusFields } from '../../api/protocol';
import { ConfirmDialog } from '../../components/confirm-dialog';
import { de, interpolate, rejectionText } from '../../i18n/de';
import type { CommandSender } from '../setup/use-continuous-jog';
import { referenceText } from './reference-text';

interface LengthReferenceDialogProps {
  /** `false`, sobald es laut Status gerade nicht geht. */
  canSet: boolean;
  onClose: () => void;
  reference: StatusFields['length_reference'];
  sendCommand: CommandSender;
  tool: StatusFields['tool'];
}

/** Merkt sich die Höhe, in der die leere Spindel oder ein Werkzeug einen festen Punkt berührt. */
export function LengthReferenceDialog({
  canSet,
  onClose,
  reference,
  sendCommand,
  tool,
}: LengthReferenceDialogProps) {
  const [problem, setProblem] = useState<string | null>(null);
  const [isUnderway, setUnderway] = useState(false);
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
  return (
    <ConfirmDialog
      canConfirm={canSet && isKnown && !isUnderway}
      confirmLabel={de.tools.rememberHeight}
      onCancel={onClose}
      onConfirm={() => void set()}
      text={isKnown ? interpolate(touches, { tool: number }) : de.tools.tellFirst}
      title={de.tools.heightTitle}
    >
      <p>{canSet || isUnderway ? de.tools.heightText : de.tools.notNow}</p>
      <p className="hint">
        {reference === null
          ? de.tools.noHeight
          : interpolate(de.tools.heightNow, { reference: referenceText(reference) })}
      </p>
      {problem === null ? null : (
        <p className="note" data-tone="danger" role="alert">
          {problem}
        </p>
      )}
    </ConfirmDialog>
  );
}
