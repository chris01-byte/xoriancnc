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

/** Drücke so, wie es der Browser meldet. jsdom kennt nicht alle Angaben zum Zeiger. */
function press(details: { button?: number; isPrimary?: boolean } = {}) {
  const event = createEvent.pointerDown(button());
  for (const [name, value] of Object.entries({ button: 0, isPrimary: true, ...details })) {
    Object.defineProperty(event, name, { value });
  }
  fireEvent(button(), event);
}

describe('StopButton', () => {
  it('SAFETY: wirkt schon beim Drücken und beim Loslassen kein zweites Mal', () => {
    press();
    expect(onStop).toHaveBeenCalledTimes(1);

    fireEvent.pointerUp(button());
    fireEvent.click(button(), { detail: 1 });
    expect(onStop).toHaveBeenCalledTimes(1);
  });

  it('SAFETY: wirkt auch mit dem zweiten Finger, für den der Browser keinen Klick meldet', () => {
    press({ isPrimary: false });

    expect(onStop).toHaveBeenCalledTimes(1);
  });

  it('lässt sich weiter mit der Tastatur bedienen', () => {
    fireEvent.click(button(), { detail: 0 });

    expect(onStop).toHaveBeenCalledTimes(1);
  });

  it('reagiert nicht auf die rechte Maustaste', () => {
    press({ button: 2 });

    expect(onStop).not.toHaveBeenCalled();
  });
});
