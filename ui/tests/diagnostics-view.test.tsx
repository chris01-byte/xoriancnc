import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import type { ApiEvent } from '../src/api/protocol';
import { MachineStore } from '../src/state/machine-store';
import { DiagnosticsView } from '../src/views/diagnostics-view';
import { fullStatus, statusDelta } from './fixtures';

describe('DiagnosticsView', () => {
  it('renders changed stream signals, lost links and the rolling event log without controls', () => {
    const store = new MachineStore();
    store.markSocketOpen();
    store.receiveStatus(fullStatus());
    store.receiveStatus(
      statusDelta(1, {
        io: {
          limits: {
            x: { min: true, max: false, home: false },
            y: { min: false, max: false, home: false },
            z: { min: false, max: false, home: false },
          },
          estop_feedback: true,
          spindle_enable: true,
          warnings: ['Keine Endschalter an Y konfiguriert'],
        },
        link: { service: 'connected', linuxcnc: 'disconnected', hostmot2: 'error' },
      }),
    );
    for (let index = 0; index < 6; index += 1) {
      store.recordEvent(event(index));
    }
    const state = store.getSnapshot();

    render(
      <DiagnosticsView connection={state.connection} events={state.events} status={state.status} />,
    );

    expect(screen.getByLabelText('Minimum: aktiv')).toBeInTheDocument();
    expect(screen.getByLabelText('Not-Aus-Rückmeldung: aktiv')).toBeInTheDocument();
    expect(screen.getByText('unterbrochen')).toBeInTheDocument();
    expect(screen.getByText('Fehler')).toBeInTheDocument();
    expect(screen.getByText('Ereignis 5')).toBeInTheDocument();
    expect(screen.queryByText('Ereignis 0')).not.toBeInTheDocument();
    expect(screen.queryByRole('button')).not.toBeInTheDocument();
  });
});

function event(index: number): ApiEvent {
  return {
    v: 1,
    type: 'event',
    event_id: `event-${index}`,
    name: 'warning',
    severity: 'warning',
    message: `Ereignis ${index}`,
    requires_ack: false,
    timestamp: `2026-07-11T10:00:0${index}Z`,
  };
}
