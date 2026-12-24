import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import type { LogApi } from '../src/api/log-api';
import type { StatusData } from '../src/api/protocol';
import { de } from '../src/i18n/de';
import { MachineStore } from '../src/state/machine-store';
import { DiagnosticsView } from '../src/views/diagnostics-view';
import { baseStatus, fullStatus, parsed, statusDelta } from './fixtures';

afterEach(cleanup);

describe('DiagnosticsView', () => {
  it('zeigt geänderte Signale, Verbindungen und Umrichterwerte aus dem Status', () => {
    const store = new MachineStore();
    store.receiveStatus(parsed(fullStatus()));
    const change = statusDelta(1, {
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
        linuxcnc: 'connected',
        linuxcnc_failure: null,
        hostmot2: 'disconnected',
        modbus: 'error',
      },
    });
    store.receiveStatus(parsed(change));
    const state = store.getSnapshot();

    renderView(state.status);

    expect(screen.getByLabelText('Minimum: aktiv')).toBeInTheDocument();
    expect(screen.getByLabelText('Not-Aus-Rückmeldung: aktiv')).toBeInTheDocument();
    expect(screen.getByText('unterbrochen')).toBeInTheDocument();
    expect(screen.getByText('Fehler')).toBeInTheDocument();
    expect(screen.getByText('Messwerte veraltet')).toBeInTheDocument();
    expect(screen.getByText('2,4 A')).toBeInTheDocument();
    expect(screen.getByText('42: Simulierter Umrichterfehler')).toBeInTheDocument();
  });

  it('zeigt die Freigabekette und verwechselt „nicht überwacht“ nie mit „in Ordnung“', () => {
    renderView({
      ...baseStatus,
      release: { granted: false, heartbeat: true, card: null, drives: false, estop_chain: true },
    });

    const text = de.diagnostics.releaseState;
    expect(signal(de.diagnostics.releaseGranted)).toHaveTextContent(text.notGranted);
    expect(signal(de.diagnostics.releaseHeartbeat)).toHaveTextContent(text.present);
    expect(signal(de.diagnostics.releaseEstopChain)).toHaveTextContent(text.closed);
    expect(signal(de.diagnostics.releaseCard)).toHaveTextContent(text.notMonitored);
    expect(signal(de.diagnostics.releaseCard)).not.toHaveClass('diagnostics-link--connected');
    expect(signal(de.diagnostics.releaseDrives)).toHaveTextContent(text.faulty);
  });

  it('zeigt ohne bereite Steuerung keine Signale, aber Verbindungen und Protokoll', () => {
    renderView({
      ...baseStatus,
      link: {
        ...baseStatus.link,
        linuxcnc: 'failed',
        linuxcnc_failure: {
          cause: 'milltask hat sich beendet.',
          during: 'operation',
          output: [],
        },
      },
    });

    expect(screen.getByText(de.diagnostics.linkState.failed)).toBeInTheDocument();
    expect(screen.getAllByText(de.diagnostics.notReady)).toHaveLength(2);
    expect(screen.queryByLabelText(/Not-Aus-Rückmeldung/)).not.toBeInTheDocument();
    expect(screen.queryByText(de.diagnostics.releaseHeartbeat)).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: de.diagnostics.logSave })).toBeInTheDocument();
  });
});

it('SAFETY: zeigt nichts Unlesbares als „inaktiv“ oder „in Ordnung“', () => {
  const status: StatusData = { ...baseStatus };
  for (const name of ['io', 'link', 'release', 'spindle'] as const) {
    const rest = { ...status };
    delete rest[name];
    renderView(rest);
    if (name === 'spindle') {
      expect(signal(de.diagnostics.current)).toHaveTextContent(de.common.unknown);
      expect(signal(de.diagnostics.driveFault)).toHaveTextContent(de.common.unknown);
    } else {
      expect(screen.getByText(de.diagnostics.unreadable)).toBeInTheDocument();
    }
    if (name === 'io') {
      expect(screen.queryByLabelText(/inaktiv/)).not.toBeInTheDocument();
    }
    cleanup();
  }
});

function renderView(status: StatusData | null) {
  const logApi: LogApi = {
    read: vi.fn<LogApi['read']>().mockReturnValue(new Promise(() => undefined)),
    download: vi.fn<LogApi['download']>(),
  };
  return render(
    <DiagnosticsView connection="online" messages={[]} logApi={logApi} status={status} />,
  );
}

function signal(label: string): HTMLElement {
  const term = screen.getByText(label);
  return term.nextElementSibling as HTMLElement;
}
