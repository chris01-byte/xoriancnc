import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { CommandResponse } from '../src/api/protocol';
import { useContinuousJog, type CommandSender } from '../src/features/setup/use-continuous-jog';
import { acceptedResponse, rejectedResponse } from './fixtures';

const start = ['jog.start', { axis: 'x', direction: 'plus', velocity_mm_min: 500 }];
const renew = ['jog.renew', { axis: 'x' }];
const stop = ['jog.stop', { axis: 'x' }];

function Harness({ sendCommand }: { sendCommand: CommandSender }) {
  const { isActive, pointerHandlers } = useContinuousJog(sendCommand);
  return (
    <button {...pointerHandlers('x', 'plus', 500)}>{isActive('x') ? 'fährt' : 'steht'}</button>
  );
}

/** Hält den Knopf gedrückt. Jede Antwort kommt von `answer`. */
function press(answer: (action: string) => Promise<CommandResponse>) {
  const sendCommand = vi.fn<CommandSender>().mockImplementation((action) => answer(action));
  const rendered = render(<Harness sendCommand={sendCommand} />);
  fireEvent.pointerDown(screen.getByRole('button'), { button: 0, pointerId: 1 });
  return { calls: sendCommand.mock.calls, unmount: rendered.unmount };
}

const accept = () => Promise.resolve(acceptedResponse('test'));
const wait = (milliseconds: number) =>
  act(async () => {
    await vi.advanceTimersByTimeAsync(milliseconds);
  });

describe('gehaltener Jog', () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => {
    cleanup();
    vi.useRealTimers();
  });

  it('beginnt einmal, erneuert alle 0,15 s und hält beim Loslassen sofort an', async () => {
    const { calls } = press(accept);

    await wait(310);
    fireEvent.pointerUp(screen.getByRole('button'), { pointerId: 1 });
    await wait(1000);

    // SAFETY: Eine Erneuerung ist nie ein neuer Start. Sonst führe die Achse nach einem
    // Verbindungsloch von selbst wieder an.
    expect(calls).toEqual([start, renew, renew, stop]);
  });

  it('erneuert nichts mehr, wenn der Totmann angehalten hat, bis neu gedrückt wird', async () => {
    const { calls } = press((action) =>
      Promise.resolve(
        action === 'jog.renew' ? rejectedResponse('test', 'jog_ended') : acceptedResponse('test'),
      ),
    );

    await wait(1000);
    expect(calls).toEqual([start, renew]);
    expect(screen.getByRole('button')).toHaveTextContent('steht');

    const button = screen.getByRole('button');
    fireEvent.pointerUp(button, { pointerId: 1 });
    fireEvent.pointerDown(button, { button: 0, pointerId: 2 });
    expect(calls).toEqual([start, renew, start]);
  });

  it.each([
    ['abgelehnt', () => Promise.resolve(rejectedResponse('test', 'busy'))],
    ['unterbrochen', () => Promise.reject(new Error('Verbindung weg'))],
  ])('hält an, wenn der Beginn %s wird', async (_name, answer) => {
    const { calls } = press(answer);

    await wait(1000);

    expect(calls).toEqual([start, stop]);
    expect(screen.getByRole('button')).toHaveTextContent('steht');
  });

  it('hält an, wenn das Fenster den Fokus verliert', () => {
    const { calls } = press(accept);

    fireEvent.blur(window);

    expect(calls).toEqual([start, stop]);
  });

  it('hält an, wenn die Ansicht verschwindet', async () => {
    const { calls, unmount } = press(accept);

    unmount();
    await wait(1000);

    expect(calls).toEqual([start, stop]);
  });
});
