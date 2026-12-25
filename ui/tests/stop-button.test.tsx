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
function pointerDown(pointerType: string, timeStamp = 1000) {
  const event = createEvent.pointerDown(button());
  Object.defineProperty(event, 'pointerType', { value: pointerType });
  Object.defineProperty(event, 'timeStamp', { value: timeStamp });
  fireEvent(button(), event);
  return event;
}
function touchStart(timeStamp = 1000) {
  const event = createEvent.touchStart(button());
  Object.defineProperty(event, 'timeStamp', { value: timeStamp });
  fireEvent(button(), event);
}
function key(name: 'keyDown' | 'keyUp', details: { key: string; repeat?: boolean }) {
  const event = createEvent[name](button(), details);
  fireEvent(button(), event);
  return event;
}
function mouseDown(details: object, timeStamp = 1000) {
  const event = createEvent.mouseDown(button(), details);
  Object.defineProperty(event, 'timeStamp', { value: timeStamp });
  fireEvent(button(), event);
}
function click(detail: number, timeStamp: number) {
  const event = createEvent.click(button(), { detail });
  Object.defineProperty(event, 'timeStamp', { value: timeStamp });
  fireEvent(button(), event);
}
const release = (timeStamp = 1500) => click(1, timeStamp);

describe('StopButton', () => {
  it('SAFETY: wirkt mit der Maus schon beim Drücken und beim Loslassen kein zweites Mal', () => {
    pointerDown('mouse');
    mouseDown({ button: 0 });
    expect(onStop).toHaveBeenCalledTimes(1);

    release();
    expect(onStop).toHaveBeenCalledTimes(1);
  });

  it('SAFETY: wirkt auch, wenn schon eine andere Maustaste gedrückt ist', () => {
    // Dann meldet der Browser keinen neuen Zeiger, nur die Taste.
    mouseDown({ button: 0, buttons: 3 });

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

  it('SAFETY: wirkt auch, wenn ein anderer Finger die Seite gerade verschiebt', () => {
    // Dann meldet der Browser für alle weiteren keinen Zeiger mehr, nur noch die Berührung.
    touchStart(1000);
    expect(onStop).toHaveBeenCalledTimes(1);
    touchStart(1200);
    expect(onStop).toHaveBeenCalledTimes(2);
  });

  it('zählt einen Finger nur einmal, der als Zeiger und als Berührung ankommt', () => {
    for (const pressedAt of [1000, 1200]) {
      pointerDown('touch', pressedAt);
      touchStart(pressedAt);
    }
    expect(onStop).toHaveBeenCalledTimes(2);
  });

  it.each(['Enter', ' '])('SAFETY: wirkt mit der Taste „%s“ schon beim Drücken', (name) => {
    // Der Browser klickt bei der Leertaste erst beim Loslassen.
    expect(key('keyDown', { key: name }).defaultPrevented).toBe(true);
    expect(onStop).toHaveBeenCalledTimes(1);

    // Wer sie hält, hält nicht hundertmal an. Nach dem Loslassen kommt auch kein Klick mehr.
    key('keyDown', { key: name, repeat: true });
    if (name === ' ') expect(key('keyUp', { key: name }).defaultPrevented).toBe(true);
    expect(onStop).toHaveBeenCalledTimes(1);
    key('keyDown', { key: name });
    expect(onStop).toHaveBeenCalledTimes(2);
  });

  it('lässt alle anderen Tasten in Ruhe', () => {
    expect(key('keyDown', { key: 'Tab' }).defaultPrevented).toBe(false);
    expect(onStop).not.toHaveBeenCalled();
  });

  it('SAFETY: folgt einer Bedienhilfe, auch nach einem halben Druck', () => {
    // Losgelassen neben dem Knopf: Dann gibt es keinen Klick.
    pointerDown('touch');
    onStop.mockClear();

    click(0, 1500);
    expect(onStop).toHaveBeenCalledTimes(1);
  });

  it('zählt auch einen Klick, zu dem niemand gedrückt hat', () => {
    pointerDown('touch', 1000);
    release(1500);
    onStop.mockClear();

    release(2000);
    expect(onStop).toHaveBeenCalledTimes(1);
    pointerDown('touch', 3000);
    release(90_000);
    expect(onStop).toHaveBeenCalledTimes(3);
  });

  it('zählt einen Druck nur einmal, auch wenn jemand den Knopf lange festhält', () => {
    mouseDown({ button: 0 }, 1000);
    release(31_000);
    expect(onStop).toHaveBeenCalledTimes(1);
  });

  it.each(['touch', 'pen'])('SAFETY: nimmt auch mit %s den Fokus an sich', (pointerType) => {
    // Sonst drückte die nächste Taste noch einmal auf „Maschine einschalten“.
    render(<button>Maschine einschalten</button>);
    screen.getByRole('button', { name: 'Maschine einschalten' }).focus();
    pointerDown(pointerType);
    expect(button()).toHaveFocus();
  });

  it('zählt einen Druck nur einmal, wenn danach schon ein anderer solcher Knopf darunter liegt', () => {
    // So ist es, wenn nach „Programm stoppen“ sofort die Tafel mit ihrem „Stopp“ erscheint.
    pointerDown('touch', 1000);
    cleanup();
    render(<StopButton onStop={onStop}>Stopp</StopButton>);
    touchStart(1000);
    release(1100);
    expect(onStop).toHaveBeenCalledTimes(1);
  });

  it.each([0, 1, 2])('SAFETY: wirkt mit jeder Maustaste: %s', (which) => {
    // Etwas anderes als Anhalten kann hier niemand meinen.
    pointerDown('mouse');
    mouseDown({ button: which });

    expect(onStop).toHaveBeenCalledTimes(1);
  });
});
