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

function hidePage() {
  const state = vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('hidden');
  fireEvent(document, new Event('visibilitychange'));
  state.mockRestore();
}

/** Der Browser meldet das Kontextmenü, bevor er es öffnet. */
function openMenu(target: HTMLElement, pointerType: string): Event {
  const event = new MouseEvent('contextmenu', { bubbles: true, cancelable: true });
  Object.defineProperty(event, 'pointerType', { value: pointerType });
  fireEvent(target, event);
  return event;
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

  // SAFETY: Jedes dieser Ereignisse kann das einzige sein, das vom Loslassen übrig bleibt.
  it.each<[string, (button: HTMLElement) => void]>([
    ['das Fenster den Fokus verliert', () => fireEvent.blur(window)],
    ['die Seite verlassen wird', () => fireEvent(window, new Event('pagehide'))],
    ['die Seite in den Hintergrund geht', hidePage],
    ['der Browser die Berührung abbricht', (b) => fireEvent.pointerCancel(b, { pointerId: 1 })],
    ['der Knopf den Zeiger verliert', (b) => fireEvent.lostPointerCapture(b, { pointerId: 1 })],
    ['der Zeiger den Knopf verlässt', (b) => fireEvent.pointerLeave(b, { pointerId: 1 })],
    ['ein Kontextmenü aufginge', (b) => openMenu(b, 'mouse')],
    ['ein Kontextmenü über die Tastatur aufginge', (b) => openMenu(b, '')],
    [
      'nur noch die rechte Taste gedrückt ist',
      (b) => fireEvent.pointerMove(b, { buttons: 2, pointerId: 1 }),
    ],
  ])('hält an, wenn %s', async (_name, happens) => {
    const { calls } = press(accept);

    happens(screen.getByRole('button'));
    await wait(1000);

    expect(calls).toEqual([start, stop]);
  });

  it('SAFETY: fährt nur mit der linken Maustaste', () => {
    // Die rechte öffnet ein Menü, und das verschluckt das Loslassen.
    const sendCommand = vi.fn<CommandSender>().mockImplementation(accept);
    render(<Harness sendCommand={sendCommand} />);
    for (const button of [1, 2]) {
      fireEvent.pointerDown(screen.getByRole('button'), { button, pointerId: 1 });
    }
    expect(sendCommand).not.toHaveBeenCalled();
  });

  it('SAFETY: Ein zweiter Finger startet nichts neu, und jeder von beiden hält an', async () => {
    const { calls } = press(accept);
    const button = screen.getByRole('button');

    fireEvent.pointerDown(button, { button: 0, pointerId: 2 });
    expect(calls).toEqual([start]);
    fireEvent.pointerUp(button, { pointerId: 1 });
    await wait(1000);
    expect(calls).toEqual([start, stop]);
  });

  it('fährt beim langen Drücken auf dem Touchscreen weiter, ohne dass ein Menü aufgeht', () => {
    const { calls } = press(accept);

    const menu = openMenu(screen.getByRole('button'), 'touch');
    fireEvent.pointerMove(screen.getByRole('button'), { buttons: 1, pointerId: 1 });

    expect(menu.defaultPrevented).toBe(true);
    expect(calls).toEqual([start]);
  });

  it('lässt das Kontextmenü in Ruhe, solange nichts fährt', () => {
    render(<Harness sendCommand={vi.fn<CommandSender>()} />);

    expect(openMenu(screen.getByRole('button'), 'mouse').defaultPrevented).toBe(false);
  });

  it('hält an, wenn die Ansicht verschwindet', async () => {
    const { calls, unmount } = press(accept);

    unmount();
    await wait(1000);

    expect(calls).toEqual([start, stop]);
  });
});
