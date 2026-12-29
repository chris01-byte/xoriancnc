import { useLayoutEffect, useRef, useState, type KeyboardEvent, type PointerEvent } from 'react';

interface OverrideSliderProps {
  disabled: boolean;
  label: string;
  minimum?: number;
  maximum: number;
  onChange: (value: number) => void;
  /** `null`, solange er nicht zu lesen ist. */
  value: number | null;
}

interface Drag {
  pointerId: number;
  /** Wo der Griff den Finger aufnahm und auf welchem Wert er da stand. */
  x: number;
  y: number;
  from: number;
  width: number;
  isFollowing: boolean;
  sent: number;
}

/** So weit muss jemand ziehen, bis der Griff folgt. Weniger ist ein Antippen oder Verrutschen. */
const slipPx = 10;
/** So viel mehr zur Seite als nach oben oder unten. Alles andere ist ein Wischen über die Seite. */
const sideways = 2;
const primaryButton = 1;
/** Sie springen um viele Prozent oder gleich ans Ende. */
const farKeys = new Set(['Home', 'End', 'PageUp', 'PageDown']);

/**
 * Regler, der nur folgt, wenn jemand seinen Griff zur Seite zieht.
 *
 * SAFETY: The slider of the browser jumps to the place that is touched. A swipe over the page or a
 * finger that missed „Stopp“ set feed or spindle to 190 %. On a tablet it lies right below „Stopp“.
 */
export function OverrideSlider({
  disabled,
  label,
  minimum = 0,
  maximum,
  onChange,
  value,
}: OverrideSliderProps) {
  const drag = useRef<Drag | null>(null);
  /** Wohin der Griff gerade gezogen ist. Was wirklich gilt, steht als Zahl daneben. */
  const [wanted, setWanted] = useState<number | null>(null);
  const letGo = () => {
    drag.current = null;
    setWanted(null);
  };
  // SAFETY: Whoever held it when the values were lost does not hold it any more. The handle stood at
  // 25 % beside „100 %“, and the next arrow key sent 26.
  const isLocked = disabled || value === null;
  if (isLocked && wanted !== null) setWanted(null);
  useLayoutEffect(() => {
    if (isLocked) drag.current = null;
  }, [isLocked]);
  /**
   * SAFETY: The browser took it for a swipe. Never back up: Somebody may have slowed down, also on
   * another device. The status comes a little later than the hand, so the same value does not count.
   */
  const giveUp = () => {
    const { current } = drag;
    const isRaised = current !== null && current.sent > current.from;
    if (isRaised && value !== null && value >= current.from) onChange(current.from);
    letGo();
  };

  const press = (event: PointerEvent<HTMLSpanElement>) => {
    if (event.button !== 0 || !event.isPrimary || isLocked) return;
    const { currentTarget, clientX, clientY, pointerId } = event;
    if (typeof currentTarget.setPointerCapture === 'function') {
      currentTarget.setPointerCapture(pointerId);
    }
    const { width } = currentTarget.parentElement!.getBoundingClientRect();
    const room = Math.max(1, width - currentTarget.getBoundingClientRect().width);
    drag.current = {
      pointerId,
      x: clientX,
      y: clientY,
      from: value,
      width: room,
      isFollowing: false,
      sent: value,
    };
  };
  const pull = ({ buttons, clientX, clientY, pointerId }: PointerEvent<HTMLSpanElement>) => {
    const { current } = drag;
    if (current === null || current.pointerId !== pointerId) return;
    if ((buttons & primaryButton) === 0) return letGo();
    if (!current.isFollowing) {
      const [aside, along] = [Math.abs(clientX - current.x), Math.abs(clientY - current.y)];
      if (Math.max(aside, along) < slipPx) return;
      // SAFETY: Whoever swipes over the page means the page, even if the finger began on the handle.
      if (aside < sideways * along) return letGo();
      current.isFollowing = true;
      current.x += Math.sign(clientX - current.x) * slipPx;
    }
    const moved = ((clientX - current.x) / current.width) * (maximum - minimum);
    const next = Math.min(maximum, Math.max(minimum, Math.round(current.from + moved)));
    if (next === current.sent) return;
    current.sent = next;
    setWanted(next);
    onChange(next);
  };

  const shown = disabled ? value : (wanted ?? value);
  return (
    <div
      className="slider"
      data-disabled={disabled || undefined}
      style={
        {
          '--part': Math.max(0, (shown ?? minimum) - minimum) / (maximum - minimum),
        } as React.CSSProperties
      }
    >
      {/* Nimmt nur Tasten an und sagt einer Bedienhilfe, was hier ist. */}
      <input
        aria-label={label}
        // SAFETY: Without the present value the slider stands somewhere, and the first touch would
        // send that.
        data-unknown={value === null || undefined}
        disabled={isLocked}
        max={maximum}
        min={minimum}
        onChange={(event) => onChange(Number(event.currentTarget.value))}
        onKeyDown={(event: KeyboardEvent) => {
          if (farKeys.has(event.key)) event.preventDefault();
        }}
        step={1}
        type="range"
        value={shown ?? minimum}
      />
      {value === null ? null : (
        <span
          aria-hidden="true"
          className="slider__handle"
          onLostPointerCapture={letGo}
          onPointerCancel={giveUp}
          onPointerDown={press}
          onPointerMove={pull}
          onPointerUp={letGo}
        />
      )}
    </div>
  );
}
