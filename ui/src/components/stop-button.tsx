import type { ComponentProps, SyntheticEvent } from 'react';

import { TouchButton } from './touch-button';

interface StopButtonProps extends Omit<
  ComponentProps<typeof TouchButton>,
  'onClick' | 'onKeyDown' | 'onKeyUp' | 'onMouseDown' | 'onPointerDown' | 'onTouchStart'
> {
  onStop: () => void;
}

/** So dicht folgt `touchstart` auf `pointerdown`, wenn beide denselben Finger meinen. */
const sameTouchMs = 30;
/** Länger hält niemand einen Knopf. Ein Klick danach gehört nicht mehr zu diesem Druck. */
const longestPressMs = 60_000;

/**
 * Wann zuletzt jemand drückte. Das gilt für alle diese Knöpfe zusammen: Nach dem Druck kann unter
 * demselben Finger schon der nächste liegen, siehe `AfterStop`.
 */
let pressedAt = Number.NEGATIVE_INFINITY;

/**
 * Knopf für alles, was anhält. Er wirkt beim Drücken, nicht erst beim Loslassen.
 *
 * SAFETY: Who presses „Stopp“ in fright holds it down, and a click only comes with the release. With
 * another finger or the palm of a hand already on the screen the browser reports no click at all,
 * and with another mouse button already down it reports no new pointer. If this other finger has
 * begun to scroll, further fingers are only reported as a touch.
 */
export function StopButton({
  children,
  className,
  onStop,
  tone = 'danger',
  ...props
}: StopButtonProps) {
  const press = ({ currentTarget, timeStamp }: SyntheticEvent<HTMLButtonElement>) => {
    pressedAt = timeStamp;
    // SAFETY: Under a finger the button used last keeps the focus. The next key would press that one,
    // and switch the machine on again.
    currentTarget.focus({ preventScroll: true });
    onStop();
  };
  return (
    <TouchButton
      className={['stop-button', className].filter(Boolean).join(' ')}
      onClick={({ detail, timeStamp }) => {
        // Eine Bedienhilfe kennt kein Drücken, nur einen Klick. Sonst hat der Druck schon gewirkt.
        if (detail === 0 || timeStamp - pressedAt > longestPressMs) onStop();
        pressedAt = Number.NEGATIVE_INFINITY;
      }}
      onKeyDown={(event) => {
        if (event.key !== 'Enter' && event.key !== ' ') return;
        // Sonst folgt beim Loslassen der Leertaste noch ein Klick.
        event.preventDefault();
        if (!event.repeat) onStop();
      }}
      onKeyUp={(event) => {
        if (event.key === ' ') event.preventDefault();
      }}
      // Jede Taste der Maus: Etwas anderes als Anhalten kann hier niemand meinen.
      onMouseDown={press}
      onPointerDown={(event) => {
        if (event.pointerType === 'mouse') return;
        // Sonst meldet der Browser denselben Finger beim Loslassen noch einmal als Maustaste.
        event.preventDefault();
        press(event);
      }}
      onTouchStart={(event) => {
        if (event.timeStamp - pressedAt > sameTouchMs) press(event);
      }}
      tone={tone}
      {...props}
    >
      {children}
    </TouchButton>
  );
}
