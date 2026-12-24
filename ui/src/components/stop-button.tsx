import type { ButtonHTMLAttributes, ReactNode } from 'react';

import { TouchButton } from './touch-button';

interface StopButtonProps extends Omit<
  ButtonHTMLAttributes<HTMLButtonElement>,
  'onClick' | 'onPointerDown'
> {
  children: ReactNode;
  onStop: () => void;
}

/**
 * Knopf für alles, was anhält. Er wirkt beim Drücken, nicht erst beim Loslassen.
 *
 * SAFETY: Who presses „Stopp“ in fright holds it down, and a click only comes with the release. With
 * another finger or the palm of a hand already on the screen the browser reports no click at all.
 */
export function StopButton({ children, className, onStop, ...props }: StopButtonProps) {
  return (
    <TouchButton
      className={['stop-button', className].filter(Boolean).join(' ')}
      // Taste und Bedienhilfe kennen kein Drücken. Nur ihr Klick zählt hier, daran ist er zu erkennen.
      onClick={(event) => {
        if (event.detail === 0) onStop();
      }}
      onPointerDown={(event) => {
        if (event.button === 0) onStop();
      }}
      tone="danger"
      {...props}
    >
      {children}
    </TouchButton>
  );
}
