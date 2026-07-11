import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { ProbeDialog } from '../src/components/probe-dialog';
import type { CommandSender } from '../src/features/setup/use-continuous-jog';
import { de } from '../src/i18n/de';
import { baseStatus } from './fixtures';

afterEach(() => cleanup());

describe('ProbeDialog', () => {
  it('confirms the start, shows the live signal, and applies a new result separately', async () => {
    const sendCommand = vi.fn<CommandSender>().mockImplementation(accepted);
    const rendered = render(
      <ProbeDialog
        events={[]}
        kind="edge"
        onClose={() => undefined}
        sendCommand={sendCommand}
        status={baseStatus}
      />,
    );

    expect(screen.getByLabelText('Tastersignal: inaktiv')).toBeInTheDocument();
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
        events={[probeEvent('probe-result-1')]}
        kind="edge"
        onClose={() => undefined}
        sendCommand={sendCommand}
        status={{ ...baseStatus, io: { ...baseStatus.io, probe: true } }}
      />,
    );

    expect(screen.getByLabelText('Tastersignal: aktiv')).toBeInTheDocument();
    expect(screen.getByText(de.probe.resultMeasured)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: de.probe.applyWcs }));
    await waitFor(() => {
      expect(sendCommand).toHaveBeenCalledWith('probe.apply', { result_id: 'result-1' });
    });
  });

  it('explains missing profile input rather than only allowing a start', () => {
    const sendCommand = vi.fn<CommandSender>().mockImplementation(accepted);
    render(
      <ProbeDialog
        events={[]}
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
        events={[]}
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
  return {
    v: 1 as const,
    type: 'event' as const,
    event_id: eventId,
    name: 'probe_result',
    severity: 'info' as const,
    message: 'gemessen',
    requires_ack: false,
    data: {
      result_id: 'result-1',
      kind: 'edge',
      outcome: 'measured',
      result: { x: 46 },
    },
    timestamp: '2026-07-11T12:00:00Z',
  };
}
