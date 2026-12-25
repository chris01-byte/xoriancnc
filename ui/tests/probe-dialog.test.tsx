import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { ProbeDialog } from '../src/components/probe-dialog';
import type { CommandSender } from '../src/features/setup/use-continuous-jog';
import { de } from '../src/i18n/de';
import type { Message } from '../src/state/machine-store';
import { pressGuard } from '../src/state/press-guard';
import { apiEvent, baseStatus, message } from './fixtures';

afterEach(() => cleanup());

describe('ProbeDialog', () => {
  it('confirms the start, shows the live signal, and applies a new result separately', async () => {
    const sendCommand = vi.fn<CommandSender>().mockImplementation(accepted);
    const rendered = render(
      <ProbeDialog
        messages={[]}
        kind="edge"
        onClose={() => undefined}
        sendCommand={sendCommand}
        status={baseStatus}
      />,
    );

    const signal = () => screen.getByText(de.probe.liveSignal).nextSibling;
    expect(signal()).toHaveTextContent(de.diagnostics.free);
    expect(screen.getByText(de.probe.tipDiameter)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: de.probe.start }));
    expect(screen.getByText(de.probe.startText)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: de.probe.startConfirm }));

    await waitFor(() => {
      expect(sendCommand).toHaveBeenCalledWith('probe.edge', {
        axis: 'x',
        direction: 'minus',
        wcs: 'g54',
      });
    });
    expect(screen.getByRole('button', { name: de.probe.abort })).toBeInTheDocument();

    rendered.rerender(
      <ProbeDialog
        messages={[message(probeEvent('probe-result-1'))]}
        kind="edge"
        onClose={() => undefined}
        sendCommand={sendCommand}
        status={{ ...baseStatus, io: { ...baseStatus.io, probe: true } }}
      />,
    );

    expect(signal()).toHaveTextContent(de.diagnostics.triggered);
    expect(screen.getByText(de.probe.resultMeasured)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: de.probe.applyWcs }));
    await waitFor(() => {
      expect(sendCommand).toHaveBeenCalledWith('probe.apply', { result_id: 'result-1' });
    });
  });

  it('SAFETY: startet und übernimmt nichts, was eben erst erschienen ist', async () => {
    pressGuard.surpriseMs = 2000;
    vi.useFakeTimers();
    const pass = (milliseconds: number) => act(() => vi.advanceTimersByTimeAsync(milliseconds));
    const dialog = (messages: Message[]) => (
      <ProbeDialog
        kind="edge"
        messages={messages}
        onClose={vi.fn()}
        sendCommand={vi.fn<CommandSender>().mockImplementation(accepted)}
        status={baseStatus}
      />
    );
    const button = (name: string) => screen.getByRole('button', { name });
    const rendered = render(dialog([]));
    fireEvent.click(button(de.probe.start));
    expect(button(de.probe.startConfirm)).toBeDisabled();
    await pass(2050);
    fireEvent.click(button(de.probe.startConfirm));
    await pass(0);

    rendered.rerender(dialog([message(probeEvent('probe-result-1'))]));
    await pass(1900);
    expect(button(de.probe.applyWcs)).toBeDisabled();
    await pass(150);
    expect(button(de.probe.applyWcs)).toBeEnabled();
    vi.useRealTimers();
  });

  it('explains missing profile input rather than only allowing a start', () => {
    const sendCommand = vi.fn<CommandSender>().mockImplementation(accepted);
    render(
      <ProbeDialog
        messages={[]}
        kind="corner"
        onClose={() => undefined}
        sendCommand={sendCommand}
        status={{
          ...baseStatus,
          io: { ...baseStatus.io, probe_configured: false, probe_parameters: null },
        }}
      />,
    );

    expect(screen.getByText(de.probe.noInput)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: de.probe.start })).toBeDisabled();
  });

  it('keeps the abort path prominent while a bore measurement is running', async () => {
    const sendCommand = vi.fn<CommandSender>().mockImplementation(accepted);
    render(
      <ProbeDialog
        messages={[]}
        kind="bore"
        onClose={() => undefined}
        sendCommand={sendCommand}
        status={baseStatus}
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: de.probe.start }));
    fireEvent.click(screen.getByRole('button', { name: de.probe.startConfirm }));
    await screen.findByRole('button', { name: de.probe.abort });
    fireEvent.click(screen.getByRole('button', { name: de.probe.abort }));

    await waitFor(() => expect(sendCommand).toHaveBeenCalledWith('probe.abort', {}));
  });
});

function accepted() {
  return Promise.resolve({
    v: 1 as const,
    type: 'command.response' as const,
    id: 'probe',
    status: 'accepted' as const,
  });
}

function probeEvent(eventId: string) {
  return apiEvent(1, {
    event_id: eventId,
    name: 'probe_result',
    data: { result_id: 'result-1', kind: 'edge', outcome: 'measured', result: { x: 46 } },
  });
}
