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
          probe: true,
          probe_configured: true,
          toolsetter_configured: true,
          probe_parameters: {
            tip_diameter_mm: 4,
            fast_feed_mm_min: 120,
            fine_feed_mm_min: 30,
            max_search_distance_mm: 50,
            retract_distance_mm: 2,
          },
          estop_feedback: true,
          spindle_enable: true,
          warnings: ['Keine Endschalter an Y konfiguriert'],
        },
        spindle: {
          direction: 'cw',
          rpm_set: 12000,
          rpm_actual: 11980,
          current_a: 2.4,
          temp_c: 52.5,
          drive_fault: { code: 42, text: 'Simulierter Umrichterfehler' },
          stale: true,
        },
        link: {
          service: 'connected',
          linuxcnc: 'disconnected',
          hostmot2: 'error',
          modbus: 'error',
        },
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
    expect(screen.getAllByText('Fehler')).toHaveLength(2);
    expect(screen.getByText('Messwerte veraltet')).toBeInTheDocument();
    expect(screen.getByText('2,4 A')).toBeInTheDocument();
    expect(screen.getByText('42: Simulierter Umrichterfehler')).toBeInTheDocument();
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
