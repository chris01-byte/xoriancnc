import type { ReactNode } from 'react';

import { de } from '../i18n/de';
import { useSettled } from '../state/press-guard';
import { Dialog } from './dialog';
import { TouchButton } from './touch-button';

interface ConfirmDialogProps {
  children?: ReactNode;
  confirmLabel: string;
  /** Ändert es sich, muss man es erst wieder lesen können. Vorgabe ist der Text. */
  content?: string;
  onCancel: () => void;
  onConfirm: () => void;
  text?: string;
  title: string;
}

/** Rückfrage mit zwei Knöpfen. Bestätigen lässt sie sich erst, wenn sie zu lesen war. */
export function ConfirmDialog({
  children,
  confirmLabel,
  content,
  onCancel,
  onConfirm,
  text,
  title,
}: ConfirmDialogProps) {
  // SAFETY: On a small screen the button that opens this lies right below the one that confirms it.
  const isSettled = useSettled(`${title}\n${content ?? text ?? ''}`);
  return (
    <Dialog onCancel={onCancel} title={title}>
      {text === undefined ? null : <p>{text}</p>}
      {children}
      <div className="dialog__actions">
        <TouchButton onClick={onCancel}>{de.common.cancel}</TouchButton>
        <TouchButton disabled={!isSettled} onClick={onConfirm} tone="primary">
          {confirmLabel}
        </TouchButton>
      </div>
    </Dialog>
  );
}
