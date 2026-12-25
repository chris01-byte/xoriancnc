import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { ToolChangeDialog } from '../src/components/tool-change-dialog';
import type { CommandSender } from '../src/features/setup/use-continuous-jog';
import { de } from '../src/i18n/de';
import { acceptedResponse, pendingToolChange, rejectedResponse } from './fixtures';

afterEach(() => cleanup());

const continueButton = () => screen.getByRole('button', { name: de.toolChange.continue });
const view = (sendCommand: CommandSender, pending = pendingToolChange, onStop = vi.fn()) => (
  <ToolChangeDialog onStop={onStop} pending={pending} sendCommand={sendCommand} />
);

describe('ToolChangeDialog', () => {
  it('bestätigt genau die offene Anforderung, und zwar einmal', async () => {
    const sendCommand = vi.fn<CommandSender>().mockResolvedValue(acceptedResponse('x'));
    const dialog = render(view(sendCommand));

    fireEvent.click(continueButton());
    await waitFor(() => expect(continueButton()).toBeDisabled());
    fireEvent.click(continueButton());
    expect(sendCommand.mock.calls).toEqual([['event.ack', { event_id: 'change-1' }]]);

    // SAFETY: Verlangt das Programm dasselbe Werkzeug noch einmal, gilt die Bestätigung nicht mehr.
    const next = { ...pendingToolChange, event_id: 'change-2' };
    screen.getByRole('button', { name: de.toolChange.stop }).focus();
    dialog.rerender(view(sendCommand, next));
    expect(continueButton()).toBeEnabled();
    expect(screen.getByRole('dialog')).toHaveFocus();
  });

  it.each([
    ['abgelehnt', () => Promise.resolve(rejectedResponse('x', 'not_executed'))],
    ['verloren', () => Promise.reject(new Error('weg'))],
  ])('lässt sich noch einmal bestätigen, wenn die erste %s wurde', async (_case, answer) => {
    const sendCommand = vi.fn<CommandSender>().mockImplementation(answer);
    render(view(sendCommand));

    fireEvent.click(continueButton());
    expect(continueButton()).toBeDisabled();
    await waitFor(() => expect(continueButton()).toBeEnabled());
  });

  it('lässt sich mit keiner Taste bestätigen und nimmt der Ansicht darunter den Fokus', () => {
    // SAFETY: Früher galt Enter überall, auch auf „Programm stoppen“ (B-16).
    const sendCommand = vi.fn<CommandSender>();
    render(<button>Start</button>);
    screen.getByRole('button', { name: 'Start' }).focus();

    render(view(sendCommand));

    expect(screen.getByRole('dialog')).toHaveFocus();
    for (const target of [
      document.body,
      screen.getByRole('button', { name: de.toolChange.stop }),
    ]) {
      fireEvent.keyDown(target, { key: 'Enter' });
    }
    expect(sendCommand).not.toHaveBeenCalled();
  });

  it('fragt bei T0 nach einer leeren Spindel', () => {
    const sendCommand = vi.fn<CommandSender>().mockResolvedValue(acceptedResponse('x'));
    const empty = { ...pendingToolChange, tool: { tool: 0 } };
    render(view(sendCommand, empty));
    expect(screen.getByText(de.toolChange.emptySpindle)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: de.toolChange.continueEmpty }));

    expect(sendCommand).toHaveBeenCalledWith('event.ack', { event_id: 'change-1' });
  });

  it('SAFETY: lässt sich jederzeit stoppen, auch während eine Bestätigung unterwegs ist', () => {
    const sendCommand = vi.fn<CommandSender>().mockReturnValue(new Promise(() => undefined));
    const onStop = vi.fn();
    render(view(sendCommand, pendingToolChange, onStop));

    fireEvent.click(continueButton());
    fireEvent.click(screen.getByRole('button', { name: de.toolChange.stop }));

    expect(onStop).toHaveBeenCalledTimes(1);
  });
});
