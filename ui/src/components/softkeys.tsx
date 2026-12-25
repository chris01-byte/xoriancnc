import { useContext, type ComponentProps, type ReactNode } from 'react';
import { createPortal } from 'react-dom';

import { de } from '../i18n/de';
import { FrameContext } from '../state/frame';
import { HoldButton } from './hold-button';
import { StopButton } from './stop-button';
import { Shape, type ShapeName } from './symbols';
import { TouchButton } from './touch-button';

const slots = [1, 2, 3, 4, 5, 6, 7, 8] as const;
export type Slot = (typeof slots)[number];

/**
 * Die senkrechte Tastenreihe rechts: was sich in dieser Ansicht tun lässt.
 *
 * SAFETY: The upper ones stop, the lower ones start something. Right below „Stopp“ there is only
 * what stops, too, or nothing. Whoever misses it in fright sets nothing going (ADR-0035).
 */
export function Softkeys({ children }: { children: ReactNode }) {
  const frame = useContext(FrameContext);
  const keys = (
    <>
      {slots.map((slot) => (
        <span className="softkey softkey--empty" key={slot} style={{ gridRow: slot }} />
      ))}
      {children}
    </>
  );
  if (frame === null) return <div className="softkeys">{keys}</div>;
  return frame.softkeys === null ? null : createPortal(keys, frame.softkeys);
}

interface SoftkeyProps extends Omit<ComponentProps<typeof TouchButton>, 'slot'> {
  /** Kleiner darunter, etwa warum es sie gerade nicht gibt. */
  detail?: string;
  /**
   * Statt `onPress` für alles, was erst wirken soll, wenn es jemand eine Sekunde lang hält. Darunter
   * steht dann `detail` oder, wie es geht.
   */
  onHeld?: () => void;
  onPress?: () => void;
  /** Statt `onPress` für alles, was anhält. Das wirkt schon beim Drücken. */
  onStop?: () => void;
  /** Platz von oben. Er ändert sich nie, auch wenn die Taste gerade nicht geht. */
  slot: Slot;
  shape?: ShapeName;
}

/** Eine Taste der senkrechten Reihe. */
export function Softkey({
  children,
  className,
  detail,
  onHeld,
  onPress,
  onStop,
  shape,
  slot,
  ...props
}: SoftkeyProps) {
  const shared = {
    ...props,
    className: ['softkey', className].filter(Boolean).join(' '),
    style: { gridRow: slot },
  };
  if (onHeld !== undefined) {
    const { className: all, disabled, style } = shared;
    return (
      <HoldButton
        className={all}
        disabled={disabled}
        onHeld={onHeld}
        style={style}
        underway={detail}
      >
        {children}
      </HoldButton>
    );
  }
  const content = (
    <>
      <span>
        {children}
        {detail === undefined ? null : <small>{detail}</small>}
      </span>
      {shape === undefined ? null : <Shape name={shape} />}
    </>
  );
  return onStop === undefined ? (
    <TouchButton onClick={onPress} {...shared}>
      {content}
    </TouchButton>
  ) : (
    <StopButton {...shared} onStop={onStop} tone="default">
      {content}
    </StopButton>
  );
}

/** Der Platz der Tastenreihe im Rahmen. */
export function SoftkeyBar({ hostRef }: { hostRef: (host: HTMLElement | null) => void }) {
  return (
    <div
      aria-label={de.softkeys}
      aria-orientation="vertical"
      className="softkeys"
      ref={hostRef}
      role="toolbar"
    />
  );
}
