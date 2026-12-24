import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { ToolChangeDialog } from '../src/components/tool-change-dialog';
import type { CommandSender } from '../src/features/setup/use-continuous-jog';
import { de } from '../src/i18n/de';

afterEach(() => cleanup());

describe('ToolChangeDialog', () => {
  it('acknowledges the exact event id', async () => {
    const sendCommand = vi.fn<CommandSender>().mockResolvedValue(accepted());
    const dismiss = vi.fn();
    render(
      <ToolChangeDialog events={[_request()]} onDismiss={dismiss} sendCommand={sendCommand} />,
    );

    fireEvent.click(screen.getByRole('button', { name: de.toolChange.continue }));

    await waitFor(() => {
      expect(sendCommand).toHaveBeenCalledWith('event.ack', { event_id: 'change-1' });
      expect(dismiss).toHaveBeenCalledWith('change-1');
    });
  });

  it('lässt sich mit keiner Taste bestätigen und nimmt der Ansicht darunter den Fokus', () => {
    // SAFETY: Früher galt Enter überall, auch auf „Programm stoppen“ (B-16).
    const sendCommand = vi.fn<CommandSender>();
    render(<button>Start</button>);
    screen.getByRole('button', { name: 'Start' }).focus();

    render(
      <ToolChangeDialog events={[_request()]} onDismiss={vi.fn()} sendCommand={sendCommand} />,
    );

    expect(screen.getByRole('dialog')).toHaveFocus();
    for (const target of [
      document.body,
      screen.getByRole('button', { name: de.toolChange.stop }),
    ]) {
      fireEvent.keyDown(target, { key: 'Enter' });
    }
    expect(sendCommand).not.toHaveBeenCalled();
  });

  it('fragt bei T0 nach einer leeren Spindel', async () => {
    const sendCommand = vi.fn<CommandSender>().mockResolvedValue(accepted());
    const empty = { ..._request(), data: { tool: 0 } };
    render(<ToolChangeDialog events={[empty]} onDismiss={vi.fn()} sendCommand={sendCommand} />);
    expect(screen.getByText(de.toolChange.emptySpindle)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: de.toolChange.continueEmpty }));

    await waitFor(() =>
      expect(sendCommand).toHaveBeenCalledWith('event.ack', { event_id: 'change-1' }),
    );
  });

  it('keeps the immediate program stop path available', async () => {
    const sendCommand = vi.fn<CommandSender>().mockResolvedValue(accepted());
    const dismiss = vi.fn();
    render(
      <ToolChangeDialog events={[_request()]} onDismiss={dismiss} sendCommand={sendCommand} />,
    );

    fireEvent.click(screen.getByRole('button', { name: de.toolChange.stop }));

    await waitFor(() => {
      expect(sendCommand).toHaveBeenCalledWith('program.stop', {});
      expect(dismiss).toHaveBeenCalledWith('change-1');
    });
  });
});

function _request() {
  return {
    v: 1 as const,
    type: 'event' as const,
    event_id: 'change-1',
    name: 'tool_change_request',
    severity: 'info' as const,
    message: 'Werkzeug wechseln',
    requires_ack: true,
    data: {
      tool: 2,
      pocket: 2,
      type: 'drill',
      length_mm: 20,
      diameter_mm: 4,
      comment: 'Bohrer 4 mm',
    },
    timestamp: '2026-07-11T10:00:00Z',
  };
}

function accepted() {
  return {
    v: 1 as const,
    type: 'command.response' as const,
    id: 'command',
    status: 'accepted' as const,
  };
}
