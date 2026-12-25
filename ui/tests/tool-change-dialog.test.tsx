import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { PendingToolChange } from '../src/api/protocol';
import { ToolChangeDialog } from '../src/components/tool-change-dialog';
import type { CommandSender } from '../src/features/setup/use-continuous-jog';
import { de } from '../src/i18n/de';
import { acceptedResponse, pendingToolChange, rejectedResponse } from './fixtures';
import { pointer } from './pointer';

const emptySpindle = { ...pendingToolChange, tool: { tool: 0 } };
const inserted = () => screen.getByRole('button', { name: 'T2 ist eingesetzt 1 Sekunde halten' });
const stop = () => screen.getByRole('button', { name: de.toolChange.stop });
const view = (sendCommand: CommandSender, pending = pendingToolChange, onStop = vi.fn()) => (
  <ToolChangeDialog inProgram onStop={onStop} pending={pending} sendCommand={sendCommand} />
);
const pass = (milliseconds: number) => act(() => vi.advanceTimersByTimeAsync(milliseconds));
const hold = async (button = inserted(), milliseconds = 1000) => {
  pointer('pointerDown', { buttons: 1 }, button);
  await pass(milliseconds);
  pointer('pointerUp', {}, button);
};

beforeEach(() => void vi.useFakeTimers());
afterEach(() => {
  fireEvent.blur(window); // Kein Finger bleibt liegen, sonst wartet der nächste Dialog auf ihn.
  cleanup();
  vi.useRealTimers();
});

describe('ToolChangeDialog', () => {
  it('SAFETY: bestätigt mit einer Sekunde Halten genau diesen Wechsel, und zwar einmal', async () => {
    const sendCommand = vi.fn<CommandSender>().mockResolvedValue(acceptedResponse('x'));
    const dialog = render(view(sendCommand));
    await pass(50);

    await hold(inserted(), 900);
    fireEvent.click(inserted());
    expect(sendCommand).not.toHaveBeenCalled();
    await hold();
    expect(inserted()).toBeDisabled();
    await hold();
    const confirmed = ['tool_change.confirm', { event_id: 'change-1', tool: 2 }];
    expect(sendCommand.mock.calls).toEqual([confirmed]);

    // SAFETY: Verlangt das Programm dasselbe Werkzeug noch einmal, gilt die Bestätigung nicht mehr.
    stop().focus();
    dialog.rerender(view(sendCommand, { ...pendingToolChange, event_id: 'change-2' }));
    await pass(50);
    expect(inserted()).toBeEnabled();
    expect(screen.getByRole('dialog')).toHaveFocus();
  });

  it('SAFETY: ein begonnenes Halten geht nicht auf den nächsten Wechsel über', async () => {
    const sendCommand = vi.fn<CommandSender>().mockResolvedValue(acceptedResponse('x'));
    const dialog = render(view(sendCommand));
    await pass(50);

    pointer('pointerDown', { buttons: 1 }, inserted());
    await pass(500);
    dialog.rerender(view(sendCommand, { ...pendingToolChange, event_id: 'change-2' }));
    await pass(3000);

    expect(sendCommand).not.toHaveBeenCalled();
  });

  it.each([
    ['abgelehnt', () => Promise.resolve(rejectedResponse('x', 'not_executed'))],
    ['verloren', () => Promise.reject(new Error('weg'))],
  ])('lässt sich noch einmal bestätigen, wenn die erste %s wurde', async (_case, answer) => {
    const sendCommand = vi.fn<CommandSender>().mockImplementation(answer);
    render(view(sendCommand));
    await pass(50);

    await hold();
    await pass(50);
    expect(inserted()).toBeEnabled();
    await hold();
    expect(sendCommand).toHaveBeenCalledTimes(2);
  });

  it('SAFETY: lässt sich mit keiner Taste bestätigen und nimmt der Ansicht darunter den Fokus', async () => {
    // Früher galt Enter überall, auch auf „Programm stoppen“ (B-16).
    const sendCommand = vi.fn<CommandSender>();
    render(<button>Start</button>);
    screen.getByRole('button', { name: 'Start' }).focus();

    render(view(sendCommand));
    await pass(50);

    expect(screen.getByRole('dialog')).toHaveFocus();
    for (const target of [document.body, stop(), inserted()]) {
      fireEvent.keyDown(target, { key: 'Enter' });
      fireEvent.click(inserted(), { detail: 0 });
      await pass(1500);
    }
    expect(sendCommand).not.toHaveBeenCalled();
  });

  it('nennt alles, woran man das Werkzeug erkennt', () => {
    render(view(vi.fn<CommandSender>()));

    const text = screen.getByRole('dialog').textContent ?? '';
    expect(text).toContain('Bitte Werkzeug T2 einsetzen.');
    expect(text).toContain(`${de.tools.types.drill}, 4 mm Durchmesser`);
    expect(text).toContain('Bohrer 4 mm');
    expect(text).toContain(de.toolChange.goesOn);
  });

  it('fragt bei T0 nach einer leeren Spindel', async () => {
    const sendCommand = vi.fn<CommandSender>().mockResolvedValue(acceptedResponse('x'));
    render(view(sendCommand, emptySpindle));
    await pass(50);
    expect(screen.getByText(de.toolChange.emptySpindle)).toBeInTheDocument();

    await hold(screen.getByRole('button', { name: /^Spindel ist leer/ }));

    const confirmed = ['tool_change.confirm', { event_id: 'change-1', tool: 0 }];
    expect(sendCommand.mock.calls).toEqual([confirmed]);
  });

  it.each([
    [true, de.toolChange.spindleAtRest, false],
    [false, de.toolChange.spindleTurning, true],
    [null, de.toolChange.spindleUnknown, true],
  ])('SAFETY: sagt, ob die Spindel steht: %s', (spindle_at_rest, text, warns) => {
    // LinuxCNC schaltet sie nur aus und wartet nicht. Gesperrt ist deshalb nichts (ADR-0027).
    const pending: PendingToolChange = { ...pendingToolChange, spindle_at_rest };
    render(view(vi.fn<CommandSender>(), pending));

    expect(screen.getByRole('status')).toHaveTextContent(text);
    expect(screen.getByRole('status').className.includes('caution')).toBe(warns);
  });

  it('SAFETY: lässt sich jederzeit stoppen, auch während eine Bestätigung unterwegs ist', async () => {
    const sendCommand = vi.fn<CommandSender>().mockReturnValue(new Promise(() => undefined));
    const onStop = vi.fn();
    render(view(sendCommand, pendingToolChange, onStop));
    await pass(50);

    await hold();
    expect(sendCommand).toHaveBeenCalledTimes(1);
    fireEvent.click(stop());

    expect(onStop).toHaveBeenCalledTimes(1);
  });

  it('spricht nur von einem Programm, wenn eines läuft', () => {
    render(
      <ToolChangeDialog
        inProgram={false}
        onStop={vi.fn()}
        pending={pendingToolChange}
        sendCommand={vi.fn<CommandSender>()}
      />,
    );
    expect(screen.getByRole('button', { name: 'Stopp' })).toBeEnabled();
  });
});
