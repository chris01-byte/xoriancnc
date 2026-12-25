import { useRef, useState, type KeyboardEvent, type PointerEvent } from 'react';

interface OverrideSliderProps {
  disabled: boolean;
  label: string;
  maximum: number;
  onChange: (value: number) => void;
  /** `null`, solange er nicht zu lesen ist. */
  value: number | null;
}

interface Drag {
  pointerId: number;
  /** Wo der Griff den Finger aufnahm und auf welchem Wert er da stand. */
  x: number;
  from: number;
  width: number;
  isFollowing: boolean;
  sent: number;
}

/** So weit muss jemand ziehen, bis der Griff folgt. Weniger ist ein Antippen oder Verrutschen. */
const slipPx = 10;
const primaryButton = 1;
/** Sie springen um viele Prozent oder gleich ans Ende. */
const farKeys = new Set(['Home', 'End', 'PageUp', 'PageDown']);

/**
 * Regler, der nur folgt, wenn jemand seinen Griff zur Seite zieht.
 *
 * SAFETY: The slider of the browser jumps to the place that is touched. A swipe over the page or a
 * finger that missed „Stopp“ set feed or spindle to 190 %. On a tablet it lies right below „Stopp“.
 */
export function OverrideSlider({ disabled, label, maximum, onChange, value }: OverrideSliderProps) {
  const drag = useRef<Drag | null>(null);
  /** Wohin der Griff gerade gezogen ist. Was wirklich gilt, steht als Zahl daneben. */
  const [wanted, setWanted] = useState<number | null>(null);
  const letGo = () => {
    drag.current = null;
    setWanted(null);
  };

  const press = (event: PointerEvent<HTMLSpanElement>) => {
    if (event.button !== 0 || !event.isPrimary || disabled || value === null) return;
    const { currentTarget, clientX, pointerId } = event;
    if (typeof currentTarget.setPointerCapture === 'function') {
      currentTarget.setPointerCapture(pointerId);
    }
    const { width } = currentTarget.parentElement!.getBoundingClientRect();
    const room = Math.max(1, width - currentTarget.getBoundingClientRect().width);
    drag.current = {
      pointerId,
      x: clientX,
      from: value,
      width: room,
      isFollowing: false,
      sent: value,
    };
  };
  const pull = ({ buttons, clientX, pointerId }: PointerEvent<HTMLSpanElement>) => {
    const { current } = drag;
    if (current === null || current.pointerId !== pointerId) return;
    if (disabled || (buttons & primaryButton) === 0) return letGo();
    if (!current.isFollowing) {
      if (Math.abs(clientX - current.x) < slipPx) return;
      current.isFollowing = true;
      current.x += Math.sign(clientX - current.x) * slipPx;
    }
    const moved = ((clientX - current.x) / current.width) * maximum;
    const next = Math.min(maximum, Math.max(0, Math.round(current.from + moved)));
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
      style={{ '--part': (shown ?? 0) / maximum } as React.CSSProperties}
    >
      {/* Nimmt nur Tasten an und sagt einer Bedienhilfe, was hier ist. */}
      <input
        aria-label={label}
        // SAFETY: Without the present value the slider stands somewhere, and the first touch would
        // send that.
        data-unknown={value === null || undefined}
        disabled={disabled || value === null}
        max={maximum}
        min={0}
        onChange={(event) => onChange(Number(event.currentTarget.value))}
        onKeyDown={(event: KeyboardEvent) => {
          if (farKeys.has(event.key)) event.preventDefault();
        }}
        step={1}
        type="range"
        value={shown ?? 0}
      />
      {value === null ? null : (
        <span
          aria-hidden="true"
          className="slider__handle"
          onLostPointerCapture={letGo}
          onPointerCancel={letGo}
          onPointerDown={press}
          onPointerMove={pull}
          onPointerUp={letGo}
        />
      )}
    </div>
  );
}
