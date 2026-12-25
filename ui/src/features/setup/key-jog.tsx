import { useEffect, useRef, useState } from 'react';

import type { Axis } from '../../api/protocol';
import { TouchButton } from '../../components/touch-button';
import { de } from '../../i18n/de';
import type { JogDirection } from './use-continuous-jog';

interface KeyJogProps {
  canJog: boolean;
  canStep: boolean;
  /** `false`, solange die Oberfläche nichts von der Maschine weiß. */
  isReady: boolean;
  onStart: (axis: Axis, direction: JogDirection) => void;
  onStep: (axis: Axis, direction: JogDirection) => void;
  onStop: (axis: Axis) => void;
}

const keyBindings: Record<string, readonly [Axis, JogDirection]> = {
  ArrowLeft: ['x', 'minus'],
  ArrowRight: ['x', 'plus'],
  ArrowUp: ['y', 'plus'],
  ArrowDown: ['y', 'minus'],
  PageUp: ['z', 'plus'],
  PageDown: ['z', 'minus'],
};
/** So lange ohne Taste, und niemand weiß mehr, dass sie fahren. */
const unusedMs = 60_000;

/**
 * Schaltet das Fahren mit Pfeil- und Bildtasten ein. Es gilt nur, solange dieser Knopf den Fokus hat.
 *
 * SAFETY: The same keys move lists, sliders and the page. In the trial the first key changed the
 * work coordinate system, the list lost the focus, and the second key moved an axis.
 */
export function KeyJog({ canJog, canStep, isReady, onStart, onStep, onStop }: KeyJogProps) {
  const [isOn, setIsOn] = useState(false);
  const [uses, setUses] = useState(0);
  const held = useRef(new Map<string, Axis>());
  if (isOn && !isReady) setIsOn(false);

  useEffect(() => {
    if (!isOn) return undefined;
    const timer = setTimeout(() => setIsOn(false), unusedMs);
    return () => clearTimeout(timer);
  }, [isOn, uses]);

  useEffect(() => {
    // SAFETY: Letting go stops the axis, whatever has the focus by now. NumLock renames a held key
    // of the number pad, its place stays the same.
    const release = ({ code }: KeyboardEvent) => {
      const axis = held.current.get(code);
      if (axis === undefined) return;
      held.current.delete(code);
      setUses((count) => count + 1);
      onStop(axis);
    };
    window.addEventListener('keyup', release);
    return () => window.removeEventListener('keyup', release);
  }, [onStop]);

  return (
    <div className="key-jog">
      <TouchButton
        aria-describedby="key-jog-hint"
        aria-pressed={isOn}
        onBlur={() => setIsOn(false)}
        onClick={(event) => {
          event.currentTarget.focus(); // Nicht jeder Browser gibt ihn beim Klicken.
          setIsOn(!isOn);
        }}
        onKeyDown={(event) => {
          const binding = keyBindings[event.key];
          if (!isOn || binding === undefined) return;
          event.preventDefault();
          setUses((count) => count + 1);
          if (event.repeat) return;
          const [axis, direction] = binding;
          if (event.shiftKey) {
            if (canStep) onStep(axis, direction);
          } else if (canJog) {
            held.current.set(event.code, axis);
            onStart(axis, direction);
          }
        }}
      >
        {isOn ? de.setup.keyJogOn : de.setup.keyJogOff}
      </TouchButton>
      <p id="key-jog-hint">{de.setup.keyJogHint}</p>
    </div>
  );
}
