import { cleanup, createEvent, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import { TouchButton } from '../src/components/touch-button';

afterEach(() => cleanup());

describe('TouchButton', () => {
  // SAFETY: Wer Enter auf „Start“ hält, startete sonst das Programm und bestätigte auch gleich den
  // Werkzeugwechsel. Der Browser klickt bei jeder Wiederholung, außer sie wird unterbunden.
  it.each([
    ['Enter', true, true],
    [' ', true, true],
    ['Enter', false, false],
    ['Tab', true, false],
  ])('Taste „%s“, Wiederholung %s: unterbunden %s', (key, repeat, prevented) => {
    render(<TouchButton>Start</TouchButton>);
    const button = screen.getByRole('button');
    const event = createEvent.keyDown(button, { key, repeat });

    fireEvent(button, event);

    expect(event.defaultPrevented).toBe(prevented);
  });
});
