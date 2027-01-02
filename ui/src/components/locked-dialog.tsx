import { de } from '../i18n/de';
import { Dialog } from './dialog';
import { TouchButton } from './touch-button';

interface LockedDialogProps {
  onClose: () => void;
  reason: string;
  title: string;
}

/** Sagt, warum es eine Funktion in dieser Version nicht gibt. */
export function LockedDialog({ onClose, reason, title }: LockedDialogProps) {
  return (
    <Dialog onCancel={onClose} title={title}>
      <p className="note" data-tone="caution">
        {reason}
      </p>
      <div className="dialog__actions">
        <TouchButton onClick={onClose}>{de.dialog.close}</TouchButton>
      </div>
    </Dialog>
  );
}
