import { useState } from 'react';

import { Dialog } from '../../components/dialog';
import { TouchButton } from '../../components/touch-button';
import { de, interpolate } from '../../i18n/de';
import { itemLabel } from './labels';

interface SkipDialogProps {
  id: string;
  onCancel: () => void;
  onSkip: (reason: string) => void;
}

/** Übergeht einen Punkt, den es an dieser Maschine nicht zu prüfen gibt. Ein Grund gehört dazu. */
export function SkipDialog({ id, onCancel, onSkip }: SkipDialogProps) {
  const [reason, setReason] = useState('');
  const texts = de.commissioning;
  const title = interpolate(texts.skipTitle, { item: itemLabel(id) });
  return (
    <Dialog onCancel={onCancel} title={title}>
      <p className="note" data-tone="caution">
        {texts.skipText}
      </p>
      <label className="field">
        <span>{texts.skipReason}</span>
        <input
          maxLength={200}
          onChange={(event) => setReason(event.currentTarget.value)}
          value={reason}
        />
      </label>
      <div className="dialog__actions">
        <TouchButton onClick={onCancel}>{de.common.cancel}</TouchButton>
        <TouchButton
          disabled={reason.trim().length < 3}
          onClick={() => onSkip(reason.trim())}
          tone="primary"
        >
          {texts.skipConfirm}
        </TouchButton>
      </div>
    </Dialog>
  );
}
