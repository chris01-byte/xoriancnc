import {
  useEffect,
  useRef,
  useState,
  type KeyboardEvent as ReactKeyboardEvent,
  type MouseEvent as ReactMouseEvent,
  type RefObject,
} from 'react';

import type { Axis } from '../../api/protocol';
import type { JogDirection } from './use-continuous-jog';

interface KeyJogOptions {
  /** Ob die Tasten gerade etwas bewegen dürfen. */
  canMove: boolean;
  /** `false`, solange die Oberfläche nichts von der Maschine weiß. */
  isReady: boolean;
  /** Dasselbe wie ein Druck auf die Taste des Kreuzes. */
  onPress: (axis: Axis, direction: JogDirection) => void;
  onRelease: (axis: Axis) => void;
}

export interface KeyJog {
  isOn: boolean;
  /** Für den Knopf, der es einschaltet. Nur solange er den Fokus hat, fahren die Tasten. */
  buttonProps: {
    'aria-pressed': boolean;
    onBlur: () => void;
    onClick: (event: ReactMouseEvent<HTMLButtonElement>) => void;
    onKeyDown: (event: ReactKeyboardEvent<HTMLButtonElement>) => void;
    ref: RefObject<HTMLButtonElement | null>;
  };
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
 * Schaltet das Fahren mit Pfeil- und Bildtasten ein. Sie tun dasselbe wie das Tastenkreuz: einen
 * Schritt oder dauernd. Es gilt nur, solange der Knopf den Fokus hat, zu sehen ist und niemand etwas
 * anderes berührt.
 *
 * SAFETY: The same keys move lists, sliders and the page. In the trial the first key changed the
 * work coordinate system, the list lost the focus, and the second key moved an axis.
 */
export function useKeyJog({ canMove, isReady, onPress, onRelease }: KeyJogOptions): KeyJog {
  const [isOn, setIsOn] = useState(false);
  const [uses, setUses] = useState(0);
  const button = useRef<HTMLButtonElement>(null);
  const held = useRef(new Map<string, Axis>());
  if (isOn && !isReady) setIsOn(false);

  useEffect(() => {
    if (!isOn) return undefined;
    const timer = setTimeout(() => setIsOn(false), unusedMs);
    return () => clearTimeout(timer);
  }, [isOn, uses]);

  useEffect(() => {
    if (!isOn) return undefined;
    // SAFETY: Neither a finger on a slider or on „Stopp“ nor the wheel of the mouse takes the focus
    // from this button. Whoever scrolls may well go on scrolling with the keys.
    const doesSomethingElse = ({ target, type }: Event) => {
      const isHere = target instanceof Node && button.current?.contains(target) === true;
      if (type === 'wheel' || !isHere) setIsOn(false);
    };
    const names = ['pointerdown', 'touchstart', 'wheel'];
    for (const name of names) {
      window.addEventListener(name, doesSomethingElse, { capture: true, passive: true });
    }
    return () => {
      for (const name of names) window.removeEventListener(name, doesSomethingElse, true);
    };
  }, [isOn]);

  useEffect(() => {
    // SAFETY: Letting go stops the axis, whatever has the focus by now. NumLock renames a held key
    // of the number pad, its place stays the same.
    const release = ({ code }: Pick<KeyboardEvent, 'code'>) => {
      const axis = held.current.get(code);
      if (axis === undefined) return;
      held.current.delete(code);
      setUses((count) => count + 1);
      onRelease(axis);
    };
    // SAFETY: While the command key is held, macOS reports the release of no other key.
    const releaseAll = ({ metaKey }: KeyboardEvent) => {
      if (metaKey) for (const code of [...held.current.keys()]) release({ code });
    };
    window.addEventListener('keyup', release);
    window.addEventListener('keydown', releaseAll, true);
    return () => {
      window.removeEventListener('keyup', release);
      window.removeEventListener('keydown', releaseAll, true);
    };
  }, [onRelease]);

  return {
    isOn,
    buttonProps: {
      'aria-pressed': isOn,
      onBlur: () => setIsOn(false),
      onClick: (event) => {
        event.currentTarget.focus(); // Nicht jeder Browser gibt ihn beim Klicken.
        setIsOn(!isOn);
      },
      onKeyDown: (event) => {
        const binding = keyBindings[event.key];
        // Mit einer Umschalttaste meint die Taste den Browser.
        const isForBrowser = event.ctrlKey || event.altKey || event.metaKey || event.shiftKey;
        if (!isOn || binding === undefined || isForBrowser) return;
        if (!event.repeat && !isInSight(event.currentTarget)) {
          // SAFETY: Whoever has scrolled away wants to scroll on, not to move an axis.
          setIsOn(false);
          return;
        }
        event.preventDefault();
        setUses((count) => count + 1);
        if (event.repeat || !canMove) return;
        const [axis, direction] = binding;
        held.current.set(event.code, axis);
        onPress(axis, direction);
      },
      ref: button,
    },
  };
}

/** Sagt, ob der Bediener den Knopf gerade vor sich hat: im Bild und von nichts verdeckt. */
function isInSight(button: HTMLElement): boolean {
  const { height, left, top, width } = button.getBoundingClientRect();
  return button.contains(document.elementFromPoint(left + width / 2, top + height / 2));
}
