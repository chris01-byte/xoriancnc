import { useRef } from 'react';
import type { ButtonHTMLAttributes, ReactNode } from 'react';

import { TouchButton } from './touch-button';

interface StopButtonProps extends Omit<
  ButtonHTMLAttributes<HTMLButtonElement>,
  'onClick' | 'onMouseDown' | 'onPointerDown'
> {
  children: ReactNode;
  onStop: () => void;
}

/**
 * Knopf für alles, was anhält. Er wirkt beim Drücken, nicht erst beim Loslassen.
 *
 * SAFETY: Who presses „Stopp“ in fright holds it down, and a click only comes with the release. With
 * another finger or the palm of a hand already on the screen the browser reports no click at all,
 * and with another mouse button already down it reports no new pointer.
 */
export function StopButton({ children, className, onStop, ...props }: StopButtonProps) {
  /** Ob der nächste Klick zu einem Druck gehört, der schon gewirkt hat. */
  const hasActed = useRef(false);
  const press = () => {
    hasActed.current = true;
    onStop();
  };
  return (
    <TouchButton
      className={['stop-button', className].filter(Boolean).join(' ')}
      onClick={(event) => {
        // Taste und Bedienhilfe kennen kein Drücken, nur einen Klick.
        if (event.detail === 0 || !hasActed.current) onStop();
        hasActed.current = false;
      }}
      onMouseDown={(event) => {
        if (event.button === 0) press();
      }}
      onPointerDown={(event) => {
        if (event.pointerType === 'mouse') return;
        // Sonst meldet der Browser denselben Finger beim Loslassen noch einmal als Maustaste.
        event.preventDefault();
        press();
      }}
      tone="danger"
      {...props}
    >
      {children}
    </TouchButton>
  );
}
