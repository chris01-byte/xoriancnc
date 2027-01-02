import { cleanup, render, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import type { LogApi } from '../src/api/log-api';
import type { FeelerState, StatusData, StatusFields } from '../src/api/protocol';
import { de } from '../src/i18n/de';
import { MachineStore } from '../src/state/machine-store';
import { DiagnosticsView } from '../src/views/diagnostics-view';
import { fakeStorage } from './fake-storage';
import { baseStatus, cardStatus, fullStatus, parsed, statusDelta, withoutField } from './fixtures';

afterEach(cleanup);

function renderView(status: StatusData | null, release: string | null = '0.15.0-a1b2c3d4') {
  const logApi: LogApi = {
    read: vi.fn<LogApi['read']>().mockReturnValue(new Promise(() => undefined)),
    download: vi.fn<LogApi['download']>(),
  };
  return render(
    <DiagnosticsView
      connection="online"
      logApi={logApi}
      messages={[]}
      release={release}
      status={status}
      storage={fakeStorage()}
    />,
  );
}

const { fine, free, noSwitch, notConnected, triggered } = de.diagnostics;
/** Taster und Messtaster melden beide dasselbe. */
function withFeelers(change: Partial<FeelerState>): StatusFields['probing'] {
  const { probe, toolsetter } = baseStatus.probing;
  return {
    ...baseStatus.probing,
    probe: { ...probe!, ...change },
    toolsetter: { ...toolsetter!, ...change },
  };
}

/** Der Wert neben einer Bezeichnung und wie auffällig er ist. */
function signal(label: string): [string | null, string | undefined] {
  const row = screen.getByText(label, { selector: 'dt' }).parentElement!;
  return [row.querySelector('dd')!.textContent, row.dataset.state];
}
function limitSwitches(axis: string): (readonly [string | null, string | undefined])[] {
  const row = screen.getByRole('rowheader', { name: axis }).closest('tr')!;
  return within(row)
    .getAllByRole('cell')
    .map((cell) => [cell.textContent, cell.dataset.state] as const);
}

describe('Signale', () => {
  it('nennt die Version, die auf der Maschine läuft, oder warum sie niemand kennt', () => {
    renderView(baseStatus);
    expect(signal(de.diagnostics.version)).toEqual(['0.15.0-a1b2c3d4', 'normal']);

    cleanup();
    renderView(null, null);
    expect(signal(de.diagnostics.version)).toEqual([de.connection.online, 'unknown']);
  });

  it('SAFETY: sagen „ausgelöst“, wenn ein Schalter ausgelöst ist, und nicht umgekehrt', () => {
    // Wörtlich und nicht aus der Sprachdatei: Vertauscht jemand sie dort, fällt es sonst nicht auf.
    const x = { min: true, max: false, home: false };
    const limits = { ...baseStatus.io.limits, x };
    renderView({ ...baseStatus, io: { ...baseStatus.io, limits, estop_feedback: false } });
    expect(limitSwitches('X').map(([text]) => text)).toEqual(['ausgelöst', 'frei', 'frei']);
    expect(signal('Not-Aus')[0]).toBe('ausgelöst');
    expect(signal('Taster')[0]).toBe('frei');
  });

  it('SAFETY: sagen „offen“, wenn die Not-Aus-Kette offen ist, und „gestört“ bei einer Störung', () => {
    const see = (isGood: boolean) => {
      const parts = { granted: isGood, heartbeat: isGood, card: isGood, drives: isGood };
      renderView({ ...baseStatus, release: { ...parts, estop_chain: isGood } });
      const words = [
        'Not-Aus-Kette',
        'Achsen und Spindel',
        'Lebenszeichen',
        'Mesa-Karte',
        'Antriebe',
      ].map((label) => signal(label)[0]);
      cleanup();
      return words;
    };
    expect(see(false)).toEqual(['offen', 'gesperrt', 'fehlt', 'gestört', 'gestört']);
    expect(see(true)).toEqual([
      'geschlossen',
      'freigegeben',
      'kommt an',
      'in Ordnung',
      'in Ordnung',
    ]);
  });

  it('heißen „ausgelöst“ und „frei“, und nur das Auffällige hat Farbe', () => {
    renderView(cardStatus);
    for (const axis of ['X', 'Y', 'Z']) {
      expect(limitSwitches(axis)).toEqual([
        [free, 'normal'],
        [free, 'normal'],
        [free, 'normal'],
      ]);
      expect(signal(`Antrieb ${axis}`)).toEqual([fine, 'normal']);
    }
    expect(signal(de.diagnostics.spindleDrive)).toEqual([fine, 'normal']);
    expect(signal(de.diagnostics.atSpeed)).toEqual(['nein', 'normal']);
    expect(signal(de.diagnostics.probe)).toEqual([free, 'normal']);
    expect(signal(de.diagnostics.estop)).toEqual([free, 'normal']);
    expect(signal(de.diagnostics.spindleEnable)).toEqual(['aus', 'normal']);
    cleanup();

    const idle = { min: false, max: false, home: false };
    renderView({
      ...baseStatus,
      io: {
        ...baseStatus.io,
        limits: {
          x: { ...idle, min: true },
          y: { ...idle, max: true },
          z: { ...idle, home: true },
        },
        estop_feedback: false,
        spindle_enable: true,
        warnings: ['Keine Endschalter an Y konfiguriert'],
      },
      probing: withFeelers({ tripped: true }),
    });
    expect(limitSwitches('X')[0]).toEqual([triggered, 'fault']);
    expect(limitSwitches('Y')[1]).toEqual([triggered, 'fault']);
    // Auf dem Referenzschalter zu stehen ist keine Störung.
    expect(limitSwitches('Z')[2]).toEqual([triggered, 'notable']);
    expect(signal(de.diagnostics.probe)).toEqual([triggered, 'notable']);
    expect(signal(de.diagnostics.toolsetter)).toEqual([triggered, 'notable']);
    expect(signal(de.diagnostics.spindleEnable)).toEqual(['ein', 'notable']);
    expect(screen.getByText('Keine Endschalter an Y konfiguriert')).toBeInTheDocument();
  });

  it('SAFETY: was nicht angeschlossen ist, heißt nie „frei“ oder „in Ordnung“', () => {
    // „Kein Schalter“ sah aus wie „nicht ausgelöst“, und X fuhr 174 mm zu weit.
    const [missing, unwired] = [
      [noSwitch, 'unknown'],
      [notConnected, 'unknown'],
    ];
    renderView(baseStatus);
    expect(limitSwitches('X')).toEqual([missing, missing, [free, 'normal']]);
    // Ohne Karte kann dort nichts etwas melden.
    expect(screen.queryByText('Antrieb X')).not.toBeInTheDocument();
    expect(screen.queryByText(de.diagnostics.spindleDrive)).not.toBeInTheDocument();
    cleanup();

    const { io } = cardStatus;
    const y = { min: null, max: false, home: null };
    renderView({
      ...cardStatus,
      io: {
        ...io,
        limits: { ...io.limits, y },
        drive_faults: { x: true, y: null, z: false },
        spindle_fault: null,
        spindle_at_speed: true,
      },
    });
    expect(signal('Antrieb X')).toEqual(['gestört', 'fault']);
    expect(signal('Antrieb Y')).toEqual(unwired);
    expect(limitSwitches('Y')).toEqual([missing, [free, 'normal'], missing]);
    expect(signal('Spindelantrieb')).toEqual(unwired);
    expect(signal('Drehzahl erreicht')).toEqual(['ja', 'notable']);
    cleanup();

    renderView({ ...cardStatus, io: { ...io, spindle_fault: true } });
    expect(signal('Spindelantrieb')).toEqual(['gestört', 'fault']);
    cleanup();

    renderView({
      ...cardStatus,
      io: { ...io, spindle_at_speed: null },
      probing: { ...cardStatus.probing, probe: null, toolsetter: null },
    });
    expect(signal(de.diagnostics.probe)).toEqual(unwired);
    expect(signal(de.diagnostics.toolsetter)).toEqual(unwired);
    expect(signal('Drehzahl erreicht')).toEqual(unwired);
    expect(signal('Antrieb X')).toEqual([fine, 'normal']);
  });

  it('SAFETY: ein Taster, den noch niemand angetippt hat, ist nicht einfach „frei“', () => {
    // Ohne Stecker sieht er genauso aus.
    renderView({ ...cardStatus, probing: withFeelers({ proven: false }) });
    expect(signal(de.diagnostics.probe)).toEqual(['frei, noch nicht geprüft', 'normal']);
    cleanup();
    renderView({ ...cardStatus, probing: withFeelers({ tripped: null }) });
    expect(signal(de.diagnostics.toolsetter)).toEqual([de.common.unknown, 'unknown']);
    cleanup();
    renderView(withoutField('probing', cardStatus));
    expect(screen.queryByText(de.diagnostics.probe)).not.toBeInTheDocument();
  });

  it('SAFETY: Not-Aus ist ausgelöst, wenn die Rückmeldung fehlt, nicht wenn sie kommt', () => {
    // „Not-Aus-Rückmeldung“ leuchtete grün, solange er nicht gedrückt war (B-51).
    renderView({ ...baseStatus, io: { ...baseStatus.io, estop_feedback: false } });
    expect(signal(de.diagnostics.estop)).toEqual([triggered, 'fault']);
  });

  it('SAFETY: was sich nicht lesen lässt, heißt nie „frei“ oder „in Ordnung“', () => {
    for (const name of ['io', 'link', 'release', 'spindle'] as const) {
      const rest: StatusData = { ...baseStatus };
      delete rest[name];
      renderView(rest);
      if (name === 'spindle') {
        expect(signal(de.diagnostics.current)).toEqual([de.common.unknown, 'unknown']);
        expect(signal(de.diagnostics.driveFault)).toEqual([de.common.unknown, 'unknown']);
      } else if (name === 'link') {
        // Ohne sie ist auch unbekannt, ob die übrigen Werte gelten.
        expect(screen.getByText(de.diagnostics.unreadable)).toBeInTheDocument();
        expect(screen.getAllByText(de.diagnostics.notReady)).toHaveLength(2);
      } else {
        expect(screen.getByText(de.diagnostics.unreadable)).toBeInTheDocument();
      }
      if (name === 'io') expect(screen.queryByText(free)).not.toBeInTheDocument();
      cleanup();
    }
  });
});

describe('Eingangsklemmen', () => {
  const terminal = (current: boolean, uses: string[] = [], isClosed: boolean | null = null) => ({
    current,
    uses,
    normally_closed: isClosed,
  });
  const withTerminals = (terminals: StatusFields['io']['terminals']): StatusData => ({
    ...cardStatus,
    io: { ...cardStatus.io, terminals },
  });
  const rows = () =>
    [...document.querySelectorAll<HTMLElement>('.terminals li')].map((row) => [
      row.textContent,
      row.dataset.state,
    ]);

  it('SAFETY: stehen alle da, auch die freien, mit Strom und dem, was daran hängt', () => {
    // Sitzt ein Draht an der falschen, sieht man es nur hier.
    renderView(
      withTerminals([
        terminal(true, ['estop'], true),
        terminal(false, ['x-min', 'x-home'], true),
        terminal(true, ['probe'], false),
        terminal(false, ['z-fault'], false),
        terminal(true),
        terminal(false),
      ]),
    );
    expect(rows()).toEqual([
      ['0Not-AusStrom', 'normal'],
      ['1Endschalter X minus, Referenz Xkein Strom', 'notable'],
      ['2TasterStrom', 'notable'],
      ['3Störung Zkein Strom', 'normal'],
      ['4freiStrom', 'normal'],
      ['5freikein Strom', 'normal'],
    ]);
  });

  it('gibt es ohne Karte nicht', () => {
    renderView(withTerminals(null));
    expect(screen.queryByText(de.diagnostics.terminals)).not.toBeInTheDocument();
  });
});

describe('Freigabekette', () => {
  const see = (release: Partial<StatusFields['release']>) =>
    renderView({ ...baseStatus, release: { ...baseStatus.release, ...release } });
  const { releaseParts } = de.diagnostics;

  it('SAFETY: „wird nicht überwacht“ sieht nie aus wie „in Ordnung“', () => {
    see({ card: null, drives: true });
    expect(signal(releaseParts.card.label)).toEqual([de.diagnostics.notMonitored, 'unknown']);
    expect(signal(releaseParts.drives.label)).toEqual([releaseParts.drives.good, 'normal']);
  });

  it('nennt jedes Glied, das fehlt. Eine ausgeschaltete Maschine ist keine Störung', () => {
    see({ granted: false, heartbeat: false, card: false, drives: false, estop_chain: false });
    expect(signal(releaseParts.granted.label)).toEqual([releaseParts.granted.bad, 'notable']);
    for (const part of ['heartbeat', 'estop_chain', 'card', 'drives'] as const) {
      expect(signal(releaseParts[part].label)).toEqual([releaseParts[part].bad, 'fault']);
    }
  });
});

describe('Verbindungen und Umrichter', () => {
  it('folgen dem Status', () => {
    const store = new MachineStore();
    store.receiveStatus(parsed(fullStatus()));
    const spindle = {
      ...baseStatus.spindle,
      temp_c: 52.5,
      drive_fault: { code: 42, text: 'Simulierter Umrichterfehler' },
      stale: true,
    };
    const link = { ...baseStatus.link, hostmot2: 'disconnected', modbus: 'error' } as const;
    store.receiveStatus(parsed(statusDelta(1, { spindle, link })));
    renderView(store.getSnapshot().status);

    expect(signal(de.diagnostics.linuxcnc)).toEqual(['verbunden', 'normal']);
    expect(signal(de.diagnostics.hostmot2)).toEqual(['unterbrochen', 'fault']);
    expect(signal(de.diagnostics.modbus)).toEqual(['Fehler', 'fault']);
    expect(signal(de.diagnostics.current)).toEqual(['2,4 A', 'notable']);
    expect(signal(de.diagnostics.temperature)).toEqual(['52,5 °C', 'notable']);
    expect(signal(de.diagnostics.driveFault)).toEqual(['42: Simulierter Umrichterfehler', 'fault']);
    expect(screen.getByText(de.diagnostics.stale)).toBeInTheDocument();
  });

  it('stehen auch ohne bereite Steuerung da, die Signale nicht', () => {
    const linuxcnc_failure = {
      cause: 'milltask hat sich beendet.',
      during: 'operation' as const,
      output: [],
    };
    renderView({
      ...baseStatus,
      link: { ...baseStatus.link, linuxcnc: 'failed', linuxcnc_failure },
    });

    expect(signal(de.diagnostics.linuxcnc)).toEqual([de.diagnostics.linkState.failed, 'fault']);
    expect(screen.getAllByText(de.diagnostics.notReady)).toHaveLength(2);
    expect(screen.queryByText(free)).not.toBeInTheDocument();
    expect(signal(de.diagnostics.current)[0]).toBe('2,4 A');
    expect(screen.getByRole('button', { name: de.diagnostics.logSave })).toBeInTheDocument();
  });

  it('sagen, ob andere Geräte zusehen, unter welcher Adresse und warum nicht', () => {
    const network = (state: 'open' | 'failed', address: string | null, cause: string | null) => ({
      ...baseStatus,
      access: { ...baseStatus.access, network: { state, address, cause } },
    });
    renderView(baseStatus);
    expect(signal(de.diagnostics.network)).toEqual(['aus', 'normal']);
    cleanup();

    renderView(network('open', 'https://fraese.local:8443', null));
    expect(signal(de.diagnostics.network)).toEqual(['https://fraese.local:8443', 'notable']);
    cleanup();

    renderView(network('failed', null, 'Das Zertifikat fehlt.'));
    expect(signal(de.diagnostics.network)).toEqual(['gestört', 'fault']);
    expect(screen.getByText('Das Zertifikat fehlt.')).toBeInTheDocument();
    cleanup();

    // Nach einem Update kennt die noch offene Seite vielleicht nicht jeden Zustand.
    renderView(network('paused' as 'open', null, null));
    expect(signal(de.diagnostics.network)).toEqual(['nicht lesbar', 'unknown']);
  });

  it('sagen ohne jeden Status, dass die Verbindung fehlt', () => {
    renderView(null);
    expect(screen.getByText(de.connection.online)).toBeInTheDocument();
    expect(signal(de.diagnostics.current)).toEqual([de.common.unknown, 'unknown']);
  });
});
