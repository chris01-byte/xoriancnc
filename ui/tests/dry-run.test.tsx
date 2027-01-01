/** Probelauf und „Sicher anfahren“ am Bildschirm (ADR-0032). */
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { Finding, ProgramCheck } from '../src/api/program-check';
import type { RunMode, StatusData, StatusFields, ZLock } from '../src/api/protocol';
import { PositionPanel } from '../src/components/position-panel';
import { ProgramBar } from '../src/components/program-bar';
import { StartDialog } from '../src/components/start-dialog';
import { TechnologyPanel } from '../src/components/technology-panel';
import type { CommandSender } from '../src/features/setup/use-continuous-jog';
import { de } from '../src/i18n/de';
import { describeMachine } from '../src/state/machine-view';
import { ExecuteView } from '../src/views/execute-view';
import {
  acceptedResponse,
  baseStatus,
  everythingAllowed,
  fakeProgramApi,
  programCheck,
  rejectedResponse,
  statusDelta,
  storeState,
  toolTable,
  withProgram,
  withoutField,
} from './fixtures';
import { openView, ServiceStub } from './service';

vi.mock('../src/viz/preview-canvas', () => ({
  PreviewCanvas: () => <div data-testid="preview-canvas" />,
}));

const onTop: ZLock = { machine_mm: 0, program_tool: 2 };
const depends: Finding = {
  code: 'depends_on_start',
  severity: 'block',
  message: '„Sicher anfahren“ geht hier nicht.',
  line: 1,
};
const low: Finding = {
  code: 'low_start',
  severity: 'confirm',
  message: 'Ist der Weg frei?',
  line: 3,
};
const firstCut = { x_mm: 12.5, y_mm: -3 };

let sendCommand: ReturnType<typeof vi.fn<CommandSender>>;
const onClose = vi.fn<() => void>();

beforeEach(() => {
  onClose.mockClear();
  sendCommand = vi.fn<CommandSender>();
});
afterEach(cleanup);

/** Was die Prüfung je Laufart ergibt. Einen Start nimmt der Service an. */
function answer(checks: Partial<Record<RunMode, Partial<ProgramCheck>>>) {
  sendCommand.mockImplementation((action, params) => {
    if (action !== 'program.check') return Promise.resolve(acceptedResponse('start'));
    const mode = params.mode as RunMode;
    const data = { ...programCheck, check_id: `check-${mode}`, mode, ...checks[mode] };
    return Promise.resolve({ ...acceptedResponse('check'), data });
  });
}

const key = (name: string | RegExp) => screen.getByRole('button', { name });
async function press(name: string) {
  await waitFor(() => expect(key(name)).toBeEnabled());
  fireEvent.click(key(name));
}
const sent = () => sendCommand.mock.calls;

describe('Die Taste „Probelauf“', () => {
  const view = (canStart = true) => (
    <ExecuteView
      api={fakeProgramApi()}
      availability={{ ...everythingAllowed, start: canStart }}
      onChooseProgram={vi.fn()}
      sendCommand={sendCommand}
      status={withProgram()}
    />
  );

  it('prüft und startet als Probelauf, nie als etwas anderes', async () => {
    answer({});
    render(view());
    fireEvent.click(key('Probelauf'));
    const dialog = screen.getByRole('dialog', { name: 'Probelauf von part.ngc' });
    await screen.findByText(de.start.nothingFound);
    expect(dialog).toHaveTextContent('Z fährt ganz nach oben und bleibt dort gesperrt');
    // SAFETY: Wer „Probelauf“ liest, glaubt leicht, es könne nichts passieren.
    expect(screen.getByText(/X und Y fahren wirklich/)).toHaveAttribute('data-tone', 'caution');
    expect(screen.queryByRole('button', { name: 'Programm starten' })).not.toBeInTheDocument();

    await press('Probelauf starten');
    await waitFor(() => expect(dialog).not.toBeInTheDocument());
    expect(sent()).toEqual([
      ['program.check', { mode: 'z_locked' }],
      ['program.start', { check_id: 'check-z_locked', mode: 'z_locked', confirmed: [] }],
    ]);
  });

  it('liegt neben „Start“, und der prüft weiter den echten Lauf', async () => {
    answer({});
    render(view());
    fireEvent.click(key('Start'));
    expect(screen.getByRole('dialog', { name: 'part.ngc starten' })).toBeInTheDocument();
    await press('Programm starten');
    await waitFor(() => expect(sent()).toHaveLength(2));
    expect(sent()[1]).toEqual([
      'program.start',
      { check_id: 'check-normal', mode: 'normal', confirmed: [] },
    ]);
  });

  it('geht nur, wenn auch ein Start ginge', () => {
    render(view(false));
    expect(key('Probelauf')).toBeDisabled();
  });
});

describe('Der Startdialog', () => {
  const dialog = (isDryRun = false, program: Partial<StatusData['program']> = {}) => (
    <StartDialog
      canStart
      isDryRun={isDryRun}
      onClose={onClose}
      program={withProgram(program).program}
      sendCommand={sendCommand}
    />
  );
  const findingOr = (text: string) => screen.findByText(text);

  it('bietet „Sicher anfahren“ an, sobald feststeht, wohin', async () => {
    answer({
      normal: { first_cut: firstCut, findings: [low] },
      safe_approach: { first_cut: firstCut },
    });
    render(dialog());
    expect(screen.queryByRole('button', { name: 'Sicher anfahren' })).not.toBeInTheDocument();
    await findingOr('Zeile 3: Ist der Weg frei?');
    expect(key('Von hier aus')).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByText(/beginnt dort, wo das Werkzeug jetzt steht/)).toBeInTheDocument();

    fireEvent.click(key('Sicher anfahren'));
    await findingOr(de.start.nothingFound);
    expect(key('Sicher anfahren')).toHaveAttribute('aria-pressed', 'true');
    // SAFETY: Was zuerst fährt und wohin, steht da, bevor jemand startet.
    expect(
      screen.getByText(
        /^Nach oben muss das Werkzeug jetzt frei sein\. Zuerst fährt Z .* bei X 12,5, Y -3\. Erst dort /,
      ),
    ).toBeInTheDocument();

    await press('Anfahren und starten');
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(sent().slice(1)).toEqual([
      ['program.check', { mode: 'safe_approach' }],
      ['program.start', { check_id: 'check-safe_approach', mode: 'safe_approach', confirmed: [] }],
    ]);
  });

  it('bietet es ohne ersten Schnitt nicht an, und im Probelauf nie', async () => {
    answer({ normal: { first_cut: null }, z_locked: { first_cut: firstCut } });
    for (const isDryRun of [false, true]) {
      render(dialog(isDryRun));
      await findingOr(de.start.nothingFound);
      expect(screen.queryByRole('group', { name: 'Anfahren' })).not.toBeInTheDocument();
      cleanup();
    }
  });

  it('SAFETY: startet „Sicher anfahren“ nicht, wenn es nicht geht, und führt zurück', async () => {
    answer({
      normal: { first_cut: firstCut },
      safe_approach: { first_cut: null, findings: [depends] },
    });
    render(dialog());
    await findingOr(de.start.nothingFound);
    fireEvent.click(key('Sicher anfahren'));
    await findingOr('Zeile 1: „Sicher anfahren“ geht hier nicht.');
    expect(key('Anfahren und starten')).toBeDisabled();
    // Wohin, weiß jetzt niemand. Dann steht auch keine Stelle da.
    expect(screen.getByText(/dann fahren X und Y über den ersten Schnitt\. Erst/)).toBeVisible();

    fireEvent.click(key('Von hier aus'));
    await press('Programm starten');
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(sent().at(-1)?.[1]).toMatchObject({ mode: 'normal', check_id: 'check-normal' });
  });

  it('SAFETY: glaubt keiner Prüfung, die für eine andere Laufart gilt', async () => {
    answer({ z_locked: { mode: 'normal' } });
    render(dialog(true));
    await findingOr(de.localErrors.invalidServiceResponse);
    expect(key('Probelauf starten')).toBeDisabled();
  });

  it('SAFETY: nimmt keinen Haken von der einen Laufart in die andere mit', async () => {
    const both = { first_cut: firstCut, findings: [low] };
    answer({ normal: both, safe_approach: both });
    render(dialog());
    fireEvent.click(await screen.findByRole('checkbox'));
    // Noch einmal dasselbe gedrückt ändert nichts.
    fireEvent.click(key('Von hier aus'));
    expect(screen.getByRole('checkbox')).toBeChecked();
    expect(sent()).toHaveLength(1);

    fireEvent.click(key('Sicher anfahren'));
    expect(await screen.findByRole('checkbox')).not.toBeChecked();
    expect(key('Anfahren und starten')).toBeDisabled();
  });

  it('wartet mit der Wahl, bis die Prüfung fertig ist', async () => {
    answer({ normal: { first_cut: firstCut } });
    render(dialog());
    await findingOr(de.start.nothingFound);
    sendCommand.mockReturnValueOnce(new Promise(() => undefined));
    fireEvent.click(key('Sicher anfahren'));
    expect(screen.getByText(de.start.checking)).toBeInTheDocument();
    expect(key('Von hier aus')).toBeDisabled();
    expect(key('Anfahren und starten')).toBeDisabled();
  });

  it('prüft nach einer Ablehnung dieselbe Laufart noch einmal', async () => {
    answer({ normal: { first_cut: firstCut }, safe_approach: { first_cut: firstCut } });
    render(dialog());
    await findingOr(de.start.nothingFound);
    fireEvent.click(key('Sicher anfahren'));
    await screen.findByText(/ersten Schnitt bei X 12,5/);
    await findingOr(de.start.nothingFound);
    await waitFor(() => expect(key('Anfahren und starten')).toBeEnabled());
    sendCommand.mockResolvedValueOnce(rejectedResponse('start', 'check_outdated', 'Zu alt.'));
    fireEvent.click(key('Anfahren und starten'));
    await findingOr('Zu alt.');
    fireEvent.click(key(de.start.checkAgain));
    await findingOr(de.start.nothingFound);
    expect(sent().at(-1)).toEqual(['program.check', { mode: 'safe_approach' }]);
  });

  it('sagt, wie tief das Programm führe, und dass Z im Probelauf trotzdem steht', async () => {
    answer({});
    const depth = () => screen.getByRole('row', { name: /^Z/ });
    render(dialog(true));
    await findingOr(de.start.nothingFound);
    expect(depth()).toHaveTextContent('Z-30,25 bis 0 mmim Probelauf gesperrt');
    expect(screen.getAllByText('im Probelauf gesperrt')).toHaveLength(1);
    cleanup();
    render(dialog());
    await findingOr(de.start.nothingFound);
    expect(depth()).not.toHaveTextContent('gesperrt');
  });

  it('hält nach einem abgebrochenen Probelauf das Teil nicht für halb fertig', async () => {
    answer({});
    for (const mode of ['normal', 'z_locked'] as const) {
      render(dialog(false, { state: 'aborted', mode }));
      await findingOr(de.start.nothingFound);
      const isTold = screen.queryByText(de.start.endedEarly) !== null;
      expect(isTold, mode).toBe(mode === 'normal');
      cleanup();
    }
  });
});

describe('Was gerade gilt', () => {
  const during = (
    z_lock: ZLock | null,
    program: Partial<StatusFields['program']> = {},
    status: Partial<StatusFields> = {},
  ) =>
    withProgram(
      { state: 'active', mode: 'z_locked', line: 3, ...program },
      { activity: 'program', z_lock, ...status },
    );
  const see = (status: StatusData) => describeMachine(storeState({ status }));

  it('SAFETY: „Probelauf“ steht genau so lange da, wie Z gesperrt ist', () => {
    // Der erste Probelauf behauptete es, und Z fuhr auf volle Tiefe (B-01, B-18).
    expect(see(during(onTop))).toMatchObject({
      kind: 'dry_run',
      tone: 'running',
      title: 'Probelauf',
      detail: 'X und Y fahren, Spindel steht',
    });
    // Vorher fährt Z nach oben, und gleich danach gehört es wieder dem Bediener.
    for (const line of [null, 3]) {
      expect(see(during(null, { line })).title).toBe('Vorgang läuft');
    }
    // Nach dem Programm hält sie noch, bis LinuxCNC die Achse wieder oben vermutet. Da fährt nichts.
    for (const state of ['finished', 'aborted'] as const) {
      expect(see(during(onTop, { state }, { activity: 'moving' }))).toMatchObject({
        kind: 'dry_run',
        title: 'Probelauf',
        detail: 'Z wird entsperrt, Spindel steht',
      });
    }
    // Was läuft, sagt allein die Sperre, auch wenn sonst nichts davon zu lesen ist.
    expect(see({ ...withoutField('program', during(onTop)) }).kind).toBe('dry_run');
    expect(see(during(onTop, { mode: 'normal' })).kind).toBe('dry_run');
  });

  it('SAFETY: sagt, wenn sich die Sperre nicht lesen lässt', () => {
    const view = see(withoutField('z_lock', during(onTop)));
    expect(view).toMatchObject({ kind: 'moving', detail: 'Nicht lesbar: Z-Sperre' });
  });

  it('sagt „Programm läuft“ erst, wenn es läuft', () => {
    // Nach dem Druck auf „Start“ gleicht die Steuerung erst ab, und der Status nennt noch den Lauf
    // von vorhin.
    for (const mode of [null, 'normal', 'z_locked'] as const) {
      const before = { mode, state: 'finished', line: 12 } as const;
      expect(see(during(null, before)).title).toBe('Vorgang läuft');
    }
    // Ist das Programm nicht zu lesen, zählt, was die Maschine tut.
    expect(see(withoutField('program', during(null))).kind).toBe('program');
  });

  it('sagt „Programm läuft“ erst, wenn „Sicher anfahren“ dort ist', () => {
    const view = (line: number | null) => see(during(null, { mode: 'safe_approach', line })).kind;
    expect(view(null)).toBe('moving');
    expect(view(1)).toBe('program');
    expect(see(during(null, { mode: 'normal', line: null })).kind).toBe('program');
  });

  it('nennt in der Pause die Pause, und „Probelauf“ steht weiter beim Programm', () => {
    const paused = during(onTop, {}, { activity: 'program_paused' });
    // SAFETY: Steht auch hier nichts von der Sperre, glaubt jemand, Z könne gleich losfahren.
    expect(see(paused)).toMatchObject({ title: 'Pause', detail: 'Z gesperrt, Spindel steht' });
    const held = during(null, {}, { activity: 'program_paused' });
    expect(see(held)).toMatchObject({ title: 'Pause', detail: 'Achsen stehen, Spindel steht' });
    const bar = () => document.querySelector('.program-bar')!;
    const { rerender } = render(<ProgramBar isDryRun program={paused.program} />);
    expect(bar()).toHaveTextContent(/^part\.ngcProbelauf/);
    rerender(<ProgramBar program={paused.program} />);
    expect(bar()).not.toHaveTextContent('Probelauf');
  });

  it('zeigt „Probelauf“ in jeder Ansicht, sobald die Sperre hält, und keinen Augenblick länger', () => {
    const service = new ServiceStub();
    service.install();
    try {
      const bar = () => document.querySelector('.program-bar')!;
      service.open(during(null, { line: null }));
      expect(bar()).not.toHaveTextContent('Probelauf');
      service.receive(statusDelta(1, { z_lock: onTop }));
      for (const view of ['setup', 'execute', 'diagnostics'] as const) {
        openView(view);
        expect(bar()).toHaveTextContent('Probelauf');
      }
      // Auch in der Pause und bis zum letzten Augenblick nach dem Programm.
      for (const activity of ['program_paused', 'moving'] as const) {
        service.receive(statusDelta(activity === 'moving' ? 3 : 2, { activity }));
        expect(bar()).toHaveTextContent('Probelauf');
      }
      service.receive(statusDelta(4, { z_lock: null }));
      expect(bar()).not.toHaveTextContent('Probelauf');
    } finally {
      service.restore();
    }
  });

  it('SAFETY: nennt ein nur geprobtes Teil nicht fertig', () => {
    const said = (program: Partial<StatusFields['program']>) => {
      render(<ProgramBar program={withProgram(program).program} />);
      const text = screen.getByText(de.execute.state).parentElement!.textContent;
      cleanup();
      return text;
    };
    expect(said({ mode: 'z_locked', state: 'finished' })).toBe('StandNur geprobt');
    expect(said({ mode: 'z_locked', state: 'aborted' })).toBe('StandAbgebrochen');
    for (const mode of ['normal', 'safe_approach'] as const) {
      expect(said({ mode, state: 'finished' })).toBe('StandFertig');
    }
  });

  it('sagt auf einem kleinen Bildschirm statt einer fehlenden Restzeit, wie es steht', () => {
    // Auf dem Telefon stand nach einem Probelauf nur „12 / 12“ da (B-384).
    const facts = (program: Partial<StatusFields['program']>) => {
      render(<ProgramBar program={withProgram(program).program} />);
      const list = document.querySelector('.program-bar dl')!;
      const shown = list.getAttribute('data-short');
      cleanup();
      return shown;
    };
    expect(facts({ mode: 'z_locked', state: 'finished', remaining_seconds: null })).toBe('state');
    expect(facts({ state: 'active', remaining_seconds: 75 })).toBe('remaining');
  });

  it.each(['work', 'machine'] as const)(
    'SAFETY: zeigt unter dem gerechneten Z das wirkliche (%s)',
    (mode) => {
      const position = { ...baseStatus.position, machine: { x: 10, y: 20, z: -62 } };
      const status = during({ machine_mm: -0.25, program_tool: 1 }, {}, { position });
      const { rerender } = render(<PositionPanel mode={mode} onChoose={vi.fn()} status={status} />);
      const row = (axis: string) => screen.getByLabelText(`Istwert ${axis}`).parentElement!;
      expect(row('Z')).toHaveTextContent('gesperrt bei Maschine -0.250');
      expect(row('Z').querySelector('output')).toHaveTextContent(
        mode === 'work' ? '-0.500' : '-62',
      );
      expect(row('Z')).not.toHaveTextContent('Restweg');
      expect(row('X')).toHaveTextContent('Restweg');
      expect(screen.getByText('Z nur gerechnet')).toBeInTheDocument();
      // Dass es der Simulator ist, steht trotzdem noch da (B-263).
      expect(screen.getByRole('heading')).toHaveTextContent(/^Simulator$/);

      rerender(<PositionPanel mode={mode} onChoose={vi.fn()} status={during(null)} />);
      expect(row('Z')).toHaveTextContent('Restweg');
      expect(screen.queryByText('Z nur gerechnet')).not.toBeInTheDocument();
    },
  );

  it('SAFETY: lässt auch dann keine Strecke wie eine Stelle aussehen', () => {
    const position = {
      ...baseStatus.position,
      measured: { x: 1, y: 2, z: 3 },
      measured_from: { x: 9, y: 18, z: -8 },
    };
    const status = during(onTop, {}, { position });
    render(<PositionPanel mode="measured" onChoose={vi.fn()} status={status} />);
    expect(screen.getByText(de.dro.distanceOnly)).toBeInTheDocument();
    expect(screen.getByText(/gesperrt bei Maschine/)).toBeInTheDocument();
  });

  it('SAFETY: nennt das Werkzeug, das steckt, und sagt, womit das Programm rechnet', () => {
    const tool = { ...baseStatus.tool, length_offset_active: true, length_offset_mm: 20 };
    const panel = (z_lock: ZLock | null, active = true) => (
      <TechnologyPanel
        canOverride
        onOverride={vi.fn()}
        status={during(z_lock, {}, { tool: { ...tool, length_offset_active: active } })}
        tools={toolTable.tools}
      />
    );
    const fact = (name: string) => screen.getByLabelText(name).closest('p')!;
    const { rerender } = render(panel(onTop));
    expect(fact('Werkzeug')).toHaveTextContent('1 Schaftfräser 10 mmProgramm: T2, Länge 20.000');
    rerender(panel({ ...onTop, program_tool: 0 }, false));
    expect(fact('Werkzeug')).toHaveTextContent('Programm: kein Werkzeug, ohne Längenkorrektur');
    // Rechnet es mit demselben, ist nichts zu unterscheiden.
    for (const z_lock of [{ ...onTop, program_tool: 1 }, null]) {
      rerender(panel(z_lock));
      expect(fact('Werkzeug')).toHaveTextContent('1 Schaftfräser 10 mmLänge 20.000');
      // Warum sie trotz „M3“ steht, sagt die Zeile selbst.
      expect(fact('Spindel').textContent!.includes('gesperrt')).toBe(z_lock !== null);
    }
  });
});

it('SAFETY: schließt den Dialog, sobald der Probelauf laut Status läuft', async () => {
  // Die Antwort auf den Start kann mit der Verbindung verloren gehen.
  answer({});
  const view = (status: StatusData) => (
    <ExecuteView
      api={fakeProgramApi()}
      availability={everythingAllowed}
      onChooseProgram={vi.fn()}
      sendCommand={sendCommand}
      status={status}
    />
  );
  const { rerender } = render(view(withProgram()));
  fireEvent.click(key('Probelauf'));
  await screen.findByText(de.start.nothingFound);
  act(() => rerender(view(withProgram({ state: 'active', mode: 'z_locked' }))));
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
});
