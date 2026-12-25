import { de } from '../i18n/de';
import { useSettled } from '../state/press-guard';
import { Dialog } from './dialog';
import { TouchButton } from './touch-button';

interface ConfirmDialogProps {
  confirmLabel: string;
  onCancel: () => void;
  onConfirm: () => void;
  text: string;
  title: string;
}

/** Kleine Rückfrage. Bestätigen lässt sie sich erst, wenn sie zu lesen war. */
export function ConfirmDialog({
  confirmLabel,
  onCancel,
  onConfirm,
  text,
  title,
}: ConfirmDialogProps) {
  // SAFETY: On a small screen the button that opens this lies right below the one that confirms it.
  const isSettled = useSettled(`${title}\n${text}`);
  return (
    <Dialog label={title}>
      <h2>{title}</h2>
      <p>{text}</p>
      <div className="confirm-dialog__actions">
        <TouchButton onClick={onCancel}>{de.setup.cancel}</TouchButton>
        <TouchButton disabled={!isSettled} onClick={onConfirm} tone="primary">
          {confirmLabel}
        </TouchButton>
      </div>
    </Dialog>
  );
}
