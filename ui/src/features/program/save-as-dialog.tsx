import { useState } from 'react';

import { Dialog } from '../../components/dialog';
import { TouchButton } from '../../components/touch-button';
import { de, interpolate } from '../../i18n/de';
import { toProgramName } from './program-name';

interface SaveAsDialogProps {
  /** Warum ein anderer Name nötig ist. */
  hint?: string;
  name: string;
  onCancel: () => void;
  onSave: (name: string) => void;
}

/**
 * Fragt nach dem Namen, unter dem ein Text gespeichert wird. Umlaute und Leerzeichen nimmt der Service
 * nicht. Was daraus wird, steht gleich darunter.
 */
export function SaveAsDialog({ hint, name: initialName, onCancel, onSave }: SaveAsDialogProps) {
  const [name, setName] = useState(initialName);
  const stored = toProgramName(name);
  return (
    <Dialog onCancel={onCancel} title={de.program.saveAs}>
      <form
        onSubmit={(event) => {
          event.preventDefault();
          onSave(stored);
        }}
      >
        {hint === undefined ? null : <p>{hint}</p>}
        <label className="field">
          <span>{de.program.saveName}</span>
          <input onChange={(event) => setName(event.currentTarget.value)} required value={name} />
        </label>
        {name === '' || stored === name ? null : (
          <p role="status">{interpolate(de.program.storedAs, { name: stored })}</p>
        )}
        <div className="dialog__actions">
          <TouchButton onClick={onCancel}>{de.common.cancel}</TouchButton>
          <TouchButton tone="primary" type="submit">
            {de.program.save}
          </TouchButton>
        </div>
      </form>
    </Dialog>
  );
}
