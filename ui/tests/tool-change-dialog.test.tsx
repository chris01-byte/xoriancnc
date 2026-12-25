import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { PendingToolChange } from '../src/api/protocol';
import { ToolChangeDialog } from '../src/components/tool-change-dialog';
import type { CommandSender } from '../src/features/setup/use-continuous-jog';
import { de } from '../src/i18n/de';
import { pressGuard } from '../src/state/press-guard';
import { acceptedResponse, pendingToolChange, rejectedResponse } from './fixtures';
import { pointer } from './pointer';

const emptySpindle = { ...pendingToolChange, tool: { tool: 0 } };
const inserted = () => screen.getByRole('button', { name: /^T2 ist eingesetzt/ });
const stop = () => screen.getByRole('button', { name: de.toolChange.stop });
const view = (sendCommand: CommandSender, pending = pendingToolChange, onStop = vi.fn()) => (
  <ToolChangeDialog
    inProgram
    key={pending.event_id}
    onStop={onStop}
    pending={pending}
    sendCommand={sendCommand}
  />
);
const pass = (milliseconds: number) => act(() => vi.advanceTimersByTimeAsync(milliseconds));
const hold = async (button = inserted(), milliseconds = 1000) => {
  pointer('pointerDown', { buttons: 1 }, button);
  await pass(milliseconds);
  // Nach der Bestätigung gibt es den Knopf nicht mehr.
  pointer('pointerUp', {}, button.isConnected ? button : document.body);
};

let count = 0;
beforeEach(() => {
  vi.useFakeTimers();
  // Die nachgebildete Uhr beginnt vor jedem Test von vorn, die echte nie.
  vi.advanceTimersByTime((count += 1) * 60_000);
});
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
    const confirmed = ['tool_change.confirm', { event_id: 'change-1', tool: 2 }];
    expect(sendCommand.mock.calls).toEqual([confirmed]);
    // An einer trägen Leitung läuft erst gleich alles an. Wer das für gescheitert hält, greift dann
    // gerade hinein.
    expect(screen.getByText(de.toolChange.confirmed)).toBeInTheDocument();
    expect(de.toolChange.confirmed).toMatch(/hände weg/i);
    expect(screen.queryByRole('button', { name: /^T2/ })).not.toBeInTheDocument();

    // SAFETY: Verlangt das Programm dasselbe Werkzeug noch einmal, gilt die Bestätigung nicht mehr.
    dialog.rerender(view(sendCommand, { ...pendingToolChange, event_id: 'change-2' }));
    await pass(50);
    expect(inserted()).toBeEnabled();
    expect(screen.getByRole('dialog')).toHaveFocus();
  });

  it('SAFETY: nennt keinen Wechsel bestätigt, der es nicht ist', async () => {
    const sendCommand = vi.fn<CommandSender>();
    sendCommand.mockResolvedValueOnce(rejectedResponse('x', 'wrong_tool'));
    const dialog = render(view(sendCommand, { ...pendingToolChange, event_id: 'abgelehnt' }));
    await pass(50);
    await hold();
    const following = { ...pendingToolChange, event_id: 'danach' };
    dialog.rerender(view(sendCommand, following));
    expect(screen.queryByText(/nächste Wechsel/)).not.toBeInTheDocument();

    // Dieselbe Anforderung noch einmal, etwa nach einer Störung der Verbindung.
    sendCommand.mockReturnValueOnce(new Promise(() => undefined));
    await pass(50);
    await hold();
    dialog.unmount();
    render(view(sendCommand, following));
    expect(screen.queryByText(/nächste Wechsel/)).not.toBeInTheDocument();
  });

  it('SAFETY: sagt, dass die Bestätigung galt, wenn gleich der nächste Wechsel folgt', async () => {
    // Beide sehen fast gleich aus. Wer glaubt, die erste hätte nicht gezählt, bestätigt noch einmal.
    const sendCommand = vi.fn<CommandSender>().mockResolvedValue(acceptedResponse('x'));
    const next = (number: number) => ({ ...pendingToolChange, event_id: `naechster-${number}` });
    const dialog = render(view(sendCommand, { ...emptySpindle, event_id: 'erster' }));
    expect(screen.queryByText(/nächste Wechsel/)).not.toBeInTheDocument();
    await pass(50);
    await hold(screen.getByRole('button', { name: /^Spindel ist leer/ }));

    dialog.rerender(view(sendCommand, next(1)));
    expect(screen.getByText(de.toolChange.previousEmpty)).toBeInTheDocument();
    await pass(50);
    await hold();
    dialog.rerender(view(sendCommand, next(2)));
    expect(screen.getByText(/^T2 ist bestätigt\. Das ist schon der nächste/)).toBeInTheDocument();
    // Es verschwindet nicht, solange er da ist. Sonst rutschten die Knöpfe.
    await pass(20_000);
    expect(screen.getByText(/^T2 ist bestätigt/)).toBeInTheDocument();

    dialog.rerender(view(sendCommand, next(3)));
    expect(screen.queryByText(/nächste Wechsel/)).not.toBeInTheDocument();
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
    [
      'abgelehnt',
      () => Promise.resolve(rejectedResponse('x', 'not_executed')),
      de.commandReasons.not_executed,
    ],
    [
      'mit einer Begründung abgelehnt',
      () => Promise.resolve(rejectedResponse('x', 'wrong_tool', 'LinuxCNC wartet auf T3.')),
      'LinuxCNC wartet auf T3.',
    ],
    ['verloren', () => Promise.reject(new Error('weg')), de.localErrors.connectionLost],
  ])('sagt, warum sie nicht gilt, wenn sie %s wurde, und nimmt die nächste', async (...test) => {
    // Die Meldungsliste liegt unter dem Dialog, am Telefon weit außerhalb des Bilds.
    const [, answer, reason] = test;
    const sendCommand = vi.fn<CommandSender>().mockImplementation(answer);
    const dialog = render(view(sendCommand));
    await pass(50);
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();

    await hold();
    await pass(50);
    const alert = screen.getByRole('alert');
    expect(alert).toHaveTextContent(reason);
    // Bei den Knöpfen, dort ist er auf jedem Bildschirm zu sehen.
    expect(alert.parentElement).toHaveClass('confirm-dialog__actions');
    expect(alert).toHaveClass('tool-change-dialog__consequence');
    expect(inserted()).toBeEnabled();

    // Solange die nächste unterwegs ist, gilt der Grund nicht mehr.
    sendCommand.mockReturnValueOnce(new Promise(() => undefined));
    await hold();
    expect(sendCommand).toHaveBeenCalledTimes(2);
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(screen.getByText(de.toolChange.confirmed)).toBeInTheDocument();

    dialog.rerender(view(sendCommand, { ...pendingToolChange, event_id: 'change-2' }));
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('SAFETY: eine späte Antwort gilt nicht für den nächsten Wechsel', async () => {
    let refuse: () => void = () => undefined;
    const sendCommand = vi.fn<CommandSender>().mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          refuse = () => resolve(rejectedResponse('x', 'not_found'));
        }),
    );
    sendCommand.mockReturnValue(new Promise(() => undefined));
    const dialog = render(view(sendCommand));
    await pass(50);
    await hold();
    dialog.rerender(view(sendCommand, { ...pendingToolChange, event_id: 'change-2' }));
    await pass(50);
    await hold();
    refuse();
    await pass(50);

    // Die zweite Bestätigung ist noch unterwegs.
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(screen.getByText(de.toolChange.confirmed)).toBeInTheDocument();
  });

  it('SAFETY: ist erst zu bestätigen, wenn ihn jemand lesen konnte', async () => {
    pressGuard.surpriseMs = 2000;
    pressGuard.letGoMs = 1000;
    render(view(vi.fn<CommandSender>()));

    await pass(1950);
    expect(inserted()).toBeDisabled();
    await pass(100);
    expect(inserted()).toBeEnabled();
  });

  it('SAFETY: wer einfach weiter hält, bestätigt nicht auch den nächsten, ungelesen', async () => {
    // So lief im Versuch die Spindel an, ohne dass jemand ein Werkzeug eingesetzt hatte.
    pressGuard.surpriseMs = 2000;
    pressGuard.letGoMs = 1000;
    const sendCommand = vi.fn<CommandSender>().mockResolvedValue(acceptedResponse('x'));
    render(view(sendCommand));

    for (let presses = 0; presses < 8; presses += 1) {
      await hold(inserted(), 1150);
      expect(inserted()).toBeDisabled();
      // Wer nur „kurz“ losließ, wie es dort stand, kam nie ans Ziel.
      expect(inserted()).toHaveTextContent('1 Sekunde loslassen, dann neu halten');
      await pass(800);
    }
    expect(sendCommand).not.toHaveBeenCalled();
    // Der Hinweis stimmt: So geht es.
    await pass(300);
    expect(inserted()).toBeEnabled();
    await hold();
    expect(sendCommand).toHaveBeenCalledTimes(1);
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
    // Ob die Spindel steht, geht vor: Am Telefon verdeckte ein langer Kommentar es ganz.
    const spindle = screen.getByRole('status').textContent;
    expect(text.indexOf(spindle)).toBeLessThan(text.indexOf('Durchmesser'));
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
    if (warns) expect(text).toMatch(/hineingreifen/i);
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
