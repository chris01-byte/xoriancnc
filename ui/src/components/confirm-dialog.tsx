import { useEffect, useRef } from 'react';

import { de } from '../i18n/de';
import { useCover } from '../state/press-guard';
import { TouchButton } from './touch-button';

interface ConfirmDialogProps {
  confirmLabel: string;
  onCancel: () => void;
  onConfirm: () => void;
  text: string;
  title: string;
}

/** Kleiner, modal fokussierter Bestätigungsdialog für WCS-Nullpunkte. */
export function ConfirmDialog({
  confirmLabel,
  onCancel,
  onConfirm,
  text,
  title,
}: ConfirmDialogProps) {
  const confirmButtonRef = useRef<HTMLButtonElement>(null);
  useCover();

  useEffect(() => {
    confirmButtonRef.current?.focus();
  }, []);

  return (
    <div aria-modal="true" className="dialog-backdrop" role="dialog" aria-label={title}>
      <section className="confirm-dialog">
        <h2>{title}</h2>
        <p>{text}</p>
        <div className="confirm-dialog__actions">
          <TouchButton onClick={onCancel}>{de.setup.cancel}</TouchButton>
          <TouchButton onClick={onConfirm} ref={confirmButtonRef} tone="primary">
            {confirmLabel}
          </TouchButton>
        </div>
      </section>
    </div>
  );
}
