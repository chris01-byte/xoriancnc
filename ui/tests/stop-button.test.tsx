import { cleanup, createEvent, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { StopButton } from '../src/components/stop-button';

let onStop: ReturnType<typeof vi.fn<() => void>>;

beforeEach(() => {
  onStop = vi.fn<() => void>();
  render(<StopButton onStop={onStop}>Stopp</StopButton>);
});
afterEach(cleanup);

const button = () => screen.getByRole('button', { name: 'Stopp' });

/** Drücke so, wie es der Browser meldet. jsdom kennt die Art des Zeigers nicht. */
function pointerDown(pointerType: string) {
  const event = createEvent.pointerDown(button());
  Object.defineProperty(event, 'pointerType', { value: pointerType });
  fireEvent(button(), event);
  return event;
}
const release = () => fireEvent.click(button(), { detail: 1 });

describe('StopButton', () => {
  it('SAFETY: wirkt mit der Maus schon beim Drücken und beim Loslassen kein zweites Mal', () => {
    pointerDown('mouse');
    fireEvent.mouseDown(button(), { button: 0 });
    expect(onStop).toHaveBeenCalledTimes(1);

    release();
    expect(onStop).toHaveBeenCalledTimes(1);
  });

  it('SAFETY: wirkt auch, wenn schon eine andere Maustaste gedrückt ist', () => {
    // Dann meldet der Browser keinen neuen Zeiger, nur die Taste.
    fireEvent.mouseDown(button(), { button: 0, buttons: 3 });

    expect(onStop).toHaveBeenCalledTimes(1);
  });

  it('SAFETY: wirkt mit jedem Finger beim Drücken, und zwar einmal', () => {
    // Für einen zweiten Finger meldet der Browser keinen Klick, für den ersten hinterher noch einen.
    const event = pointerDown('touch');
    expect(onStop).toHaveBeenCalledTimes(1);
    expect(event.defaultPrevented).toBe(true);

    release();
    expect(onStop).toHaveBeenCalledTimes(1);
  });

  it('SAFETY: lässt sich weiter mit der Tastatur bedienen, auch nach einem halben Druck', () => {
    // Losgelassen neben dem Knopf: Dann gibt es keinen Klick.
    pointerDown('touch');
    onStop.mockClear();

    fireEvent.click(button(), { detail: 0 });
    expect(onStop).toHaveBeenCalledTimes(1);
  });

  it('zählt auch einen Klick, zu dem niemand gedrückt hat', () => {
    release();
    expect(onStop).toHaveBeenCalledTimes(1);
  });

  it('reagiert nicht auf die rechte Maustaste', () => {
    pointerDown('mouse');
    fireEvent.mouseDown(button(), { button: 2 });

    expect(onStop).not.toHaveBeenCalled();
  });
});
