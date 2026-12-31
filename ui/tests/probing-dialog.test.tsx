import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import type {
  CommandResponse,
  ProbingKind,
  StatusData,
  StatusFields,
  ToolEntry,
} from '../src/api/protocol';
import { ProbingDialog } from '../src/features/probing/probing-dialog';
import type { CommandSender } from '../src/features/setup/use-continuous-jog';
import { de } from '../src/i18n/de';
import { pressGuard } from '../src/state/press-guard';
import {
  acceptedResponse,
  baseStatus,
  probeStatus,
  rejectedResponse,
  toolTable,
  withResult,
} from './fixtures';

afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

const atThePart = ['edge', 'corner_outside', 'corner_inside', 'bore', 'surface'] as const;
const ofTheTool = ['tool_length', 'calibrate_toolsetter', 'calibrate_length', 'calibrate_tip'];
const texts = de.probing;
const mill = toolTable.tools[0] as ToolEntry;
const probe: ToolEntry = { ...mill, tool: 99, pocket: 99, type: 'probe', diameter_mm: 4 };
const faceMill: ToolEntry = { ...mill, tool: 3, pocket: 3, type: 'face_mill', diameter_mm: 50 };

const press = (name: string | RegExp) => fireEvent.click(screen.getByRole('button', { name }));
const button = (name: string | RegExp) => screen.getByRole('button', { name });
const dialog = () => screen.getByRole('dialog');
const field = (label: string) => screen.getByLabelText(label);
const type = (label: string, value: string) =>
  fireEvent.change(field(label), { target: { value } });

/** Ein offener Dialog. Der Status kommt vom Test, wie sonst vom Service. */
function open(status: StatusData | null = probeStatus, kinds: readonly string[] = atThePart) {
  const sendCommand = vi
    .fn<CommandSender>()
    .mockImplementation(() => Promise.resolve(acceptedResponse('x')));
  const [onClose, onZero] = [vi.fn(), vi.fn()];
  const onSave = vi.fn<(entry: ToolEntry) => Promise<string | null>>().mockResolvedValue(null);
  const view = (seen: StatusData | null) => (
    <ProbingDialog
      kinds={kinds as readonly ProbingKind[]}
      onClose={onClose}
      onSave={onSave}
      onZero={onZero}
      question={texts.choose}
      sendCommand={sendCommand}
      status={seen}
      title={texts.title}
      tools={[mill, faceMill, probe]}
    />
  );
  const { rerender } = render(view(status));
  return {
    onClose,
    onSave,
    onZero,
    sendCommand,
    show: (seen: StatusData | null) => rerender(view(seen)),
  };
}

const withTool = (number: number, change: Partial<StatusFields> = {}): StatusFields => ({
  ...baseStatus,
  tool: { ...baseStatus.tool, number },
  ...change,
});
const running = (kind: ProbingKind): StatusFields => ({
  ...probeStatus,
  activity: 'probing',
  probing: { ...probeStatus.probing, running: kind },
});

describe('Antasten vorbereiten', () => {
  it.each([
    ['links', { axis: 'x', direction: 'minus' }],
    ['rechts', { axis: 'x', direction: 'plus' }],
    ['vorn', { axis: 'y', direction: 'minus' }],
    ['hinten', { axis: 'y', direction: 'plus' }],
  ])('SAFETY: liegt das Teil %s, sucht er genau dort', async (side, params) => {
    const { sendCommand } = open();
    press(texts.kinds.edge);
    // Wohin es geht, ist nie vorgewählt.
    expect(button(texts.start)).toBeDisabled();
    expect(dialog()).toHaveTextContent(texts.why.choose);
    press(side);
    expect(button(side)).toHaveAttribute('aria-pressed', 'true');
    expect(dialog()).toHaveTextContent(texts.warning);
    press(texts.start);
    await waitFor(() => expect(sendCommand).toHaveBeenCalledExactlyOnceWith('probe.edge', params));
  });

  it.each([
    ['corner_outside', 'vorn links', 'plus', 'plus'],
    ['corner_outside', 'vorn rechts', 'minus', 'plus'],
    ['corner_outside', 'hinten links', 'plus', 'minus'],
    ['corner_outside', 'hinten rechts', 'minus', 'minus'],
    ['corner_inside', 'vorn links', 'minus', 'minus'],
    ['corner_inside', 'vorn rechts', 'plus', 'minus'],
    ['corner_inside', 'hinten links', 'minus', 'plus'],
    ['corner_inside', 'hinten rechts', 'plus', 'plus'],
  ] as const)('SAFETY: %s %s sucht nach X %s und Y %s', async (kind, corner, x, y) => {
    const { sendCommand } = open();
    press(texts.kinds[kind]);
    expect(button(texts.start)).toBeDisabled();
    press(corner);
    expect(button(corner)).toHaveAttribute('aria-pressed', 'true');
    press(texts.start);
    const distance = kind === 'corner_outside' ? { distance_mm: 10 } : {};
    await waitFor(() =>
      expect(sendCommand).toHaveBeenCalledWith(`probe.${kind}`, {
        x_direction: x,
        y_direction: y,
        ...distance,
      }),
    );
  });

  it('nimmt für den Abstand von der Ecke nur, was der Service auch nimmt', () => {
    open();
    press(texts.kinds.corner_outside);
    press('vorn links');
    for (const [text, isFine] of [
      ['1,9', false],
      ['2', true],
      ['12,5', true],
      ['100', true],
      ['101', false],
      ['', false],
    ] as const) {
      type(texts.distance, text);
      if (isFine) expect(button(texts.start)).toBeEnabled();
      else {
        expect(button(texts.start)).toBeDisabled();
        expect(dialog()).toHaveTextContent(texts.why.noDistance);
      }
    }
  });

  it('kennt den Durchmesser des Rings nicht von selbst', async () => {
    const { sendCommand } = open(probeStatus, ofTheTool);
    press(texts.kinds.calibrate_tip);
    for (const text of ['', '4,9', '201']) {
      type(texts.ring, text);
      expect(button(texts.start)).toBeDisabled();
      expect(dialog()).toHaveTextContent(texts.why.noRing);
    }
    type(texts.ring, '22,002');
    press(texts.start);
    await waitFor(() =>
      expect(sendCommand).toHaveBeenCalledWith('probe.calibrate_tip', { diameter_mm: 22.002 }),
    );
  });

  it.each([
    ['surface', probeStatus],
    ['bore', probeStatus],
    ['calibrate_length', probeStatus],
  ] as const)('%s braucht keine Angaben', async (kind, status) => {
    const { sendCommand } = open(status, [...atThePart, ...ofTheTool]);
    press(texts.kinds[kind]);
    press(texts.start);
    await waitFor(() => expect(sendCommand).toHaveBeenCalledWith(`probe.${kind}`, {}));
  });

  it.each(['tool_length', 'calibrate_toolsetter'] as const)(
    'SAFETY: %s nennt das Werkzeug, das vor ihm steht',
    async (kind) => {
      const { sendCommand } = open(withTool(1), ofTheTool);
      press(texts.kinds[kind]);
      press(texts.startMeasuring);
      await waitFor(() => expect(sendCommand).toHaveBeenCalledWith(`probe.${kind}`, { tool: 1 }));
    },
  );

  const spindle = (change: Partial<StatusFields['spindle']>) => ({
    ...probeStatus,
    spindle: { ...baseStatus.spindle, ...change },
  });
  const feeling = (change: Partial<StatusFields['probing']>, status = probeStatus) => ({
    ...status,
    probing: { ...status.probing, ...change },
  });
  const { probe: itself, toolsetter } = baseStatus.probing;
  const tripped = { ...itself, tripped: true } as StatusFields['probing']['probe'];

  it.each<[string, ProbingKind, StatusData | null, string]>([
    ['nichts zu lesen ist', 'edge', null, texts.why.unknown],
    ['er nicht zu lesen ist', 'edge', { ...probeStatus, probing: undefined }, texts.why.unknown],
    ['es keinen gibt', 'bore', feeling({ probe: null }), texts.why.noProbe],
    [
      'es keinen Messtaster gibt',
      'tool_length',
      feeling({ toolsetter: null }, withTool(1)),
      texts.why.noToolsetter,
    ],
    ['etwas fährt', 'edge', { ...probeStatus, activity: 'jogging' }, texts.why.notNow],
    [
      'die Referenz fehlt',
      'edge',
      { ...probeStatus, homed: { x: true, y: true, z: false } },
      texts.why.notNow,
    ],
    [
      'niemand weiß, was steckt',
      'edge',
      { ...probeStatus, tool: { ...probeStatus.tool, confirmed: false } },
      texts.why.tellFirst,
    ],
    [
      'ein Wechsel abgebrochen ist',
      'edge',
      { ...probeStatus, tool: { ...probeStatus.tool, doubtful_numbers: [1] } },
      texts.why.tellFirst,
    ],
    ['ein Fräser steckt', 'edge', withTool(1), 'Dafür muss T99 stecken, der Taster.'],
    ['nichts steckt', 'edge', withTool(0), 'Laut Steuerung ist die Spindel leer.'],
    ['nichts steckt', 'tool_length', withTool(0), texts.why.needsTool],
    ['der Taster steckt', 'tool_length', withTool(99), 'Er gehört nicht auf den Messtaster'],
    ['die Spindel läuft', 'edge', spindle({ direction: 'cw' }), texts.why.spindleOn],
    ['sie noch ausläuft', 'edge', spindle({ at_rest: false }), texts.why.spindleTurning],
    ['er ausgelöst ist', 'edge', feeling({ probe: tripped }), texts.why.tripped.probe],
    [
      'niemand weiß, ob er frei ist',
      'edge',
      feeling({ probe: { ...tripped, tripped: null } as typeof tripped }),
      texts.why.unknown,
    ],
    [
      'etwas auf dem Messtaster liegt',
      'tool_length',
      feeling({ toolsetter: { ...toolsetter, tripped: true } as typeof toolsetter }, withTool(1)),
      texts.why.tripped.toolsetter,
    ],
    [
      'er nicht eingerichtet ist',
      'tool_length',
      feeling({ toolsetter: { ...toolsetter, reference: null } as typeof toolsetter }, withTool(1)),
      texts.why.notSetUp,
    ],
    [
      'keine Bezugshöhe gemerkt ist',
      'calibrate_length',
      { ...probeStatus, length_reference: null },
      texts.why.noHeight,
    ],
  ])('SAFETY: startet nicht, wenn %s (%s), und sagt es', (_case, kind, status, why) => {
    const { sendCommand } = open(status, [...atThePart, ...ofTheTool]);
    press(texts.kinds[kind]);
    if (kind === 'edge') press('rechts');
    expect(dialog()).toHaveTextContent(why);
    const start = button(new RegExp(`^(${texts.start}|${texts.startMeasuring})$`));
    expect(start).toBeDisabled();
    fireEvent.click(start);
    expect(sendCommand).not.toHaveBeenCalled();
  });

  it('richtet den Messtaster auch ein, wenn er noch keine Höhe hat', () => {
    open(
      feeling({ toolsetter: { ...toolsetter, reference: null } as typeof toolsetter }, withTool(1)),
      ofTheTool,
    );
    press(texts.kinds.calibrate_toolsetter);
    expect(dialog()).toHaveTextContent('T1 steht mit 35 mm in der Tabelle.');
    expect(button(texts.startMeasuring)).toBeEnabled();
  });

  it('SAFETY: startet erst, wenn sich das Signal gezeigt hat, und zeigt es dabei', () => {
    const fresh = (change: object) => feeling({ probe: { ...itself, ...change } as typeof itself });
    const { show } = open(fresh({ proven: false }));
    press(texts.kinds.surface);
    const signal = () => screen.getByText(texts.signal.probe).nextSibling;
    expect(signal()).toHaveTextContent(de.diagnostics.free);
    expect(dialog()).toHaveTextContent(texts.prove.probe);
    expect(button(texts.start)).toBeDisabled();
    show(fresh({ proven: false, tripped: true }));
    expect(signal()).toHaveTextContent(de.diagnostics.triggered);
    expect(button(texts.start)).toBeDisabled();
    show(fresh({ proven: true }));
    expect(dialog()).not.toHaveTextContent(texts.prove.probe);
    expect(button(texts.start)).toBeEnabled();
  });

  it('SAFETY: misst ein breites Werkzeug erst, wenn eine Schneide richtig steht', async () => {
    const left = { ...toolsetter, tooth_direction: 'minus' } as typeof toolsetter;
    const { sendCommand, show } = open(withTool(3), ofTheTool);
    press(texts.kinds.tool_length);
    expect(dialog()).toHaveTextContent('bis eine Schneide genau nach rechts zeigt');
    show(feeling({ toolsetter: left }, withTool(3)));
    expect(dialog()).toHaveTextContent('bis eine Schneide genau nach links zeigt');
    expect(button(texts.startMeasuring)).toBeDisabled();
    fireEvent.click(screen.getByRole('checkbox', { name: texts.toothIsThere }));
    press(texts.startMeasuring);
    await waitFor(() => expect(sendCommand).toHaveBeenCalledWith('probe.tool_length', { tool: 3 }));
  });

  it('SAFETY: sagt, dass die Achsen inzwischen woanders stehen', () => {
    const at = (x: number, status: StatusFields) => ({
      ...status,
      position: { ...status.position, machine: { ...status.position.machine, x } },
    });
    const { show } = open(probeStatus);
    press(texts.kinds.bore);
    show(at(10.01, probeStatus));
    expect(dialog()).not.toHaveTextContent(texts.moved);
    show(at(14, probeStatus));
    expect(dialog()).toHaveTextContent(texts.moved);
    cleanup();
    // Zum Messtaster fährt Z zuerst ganz nach oben, gleich von wo.
    const second = open(withTool(1), ofTheTool);
    press(texts.kinds.tool_length);
    second.show(at(14, withTool(1)));
    expect(dialog()).not.toHaveTextContent(texts.moved);
  });

  it('SAFETY: startet nicht zweimal, auch wenn der Status noch nichts davon weiß', async () => {
    const { sendCommand, show } = open();
    press(texts.kinds.surface);
    press(texts.start);
    await act(async () => undefined);
    expect(button(texts.start)).toBeDisabled();
    press(texts.start);
    expect(sendCommand).toHaveBeenCalledTimes(1);
    show(running('surface'));
    expect(screen.queryByRole('button')).not.toBeInTheDocument();
  });

  it.each([
    ['mit dem Grund des Service', () => rejectedResponse('x', 'busy', 'Es fährt schon.')],
    ['ohne Verbindung', () => Promise.reject(new Error('weg'))],
  ])('sagt, warum er nicht beginnt, %s, und lässt es noch einmal versuchen', async (_c, answer) => {
    const { sendCommand } = open();
    sendCommand.mockImplementation(() => Promise.resolve(answer()) as Promise<CommandResponse>);
    press(texts.kinds.surface);
    press(texts.start);
    const why = _c.startsWith('mit') ? 'Es fährt schon.' : de.localErrors.connectionLost;
    expect(await screen.findByText(why)).toBeInTheDocument();
    expect(button(texts.start)).toBeEnabled();
    press(texts.back);
    press(texts.kinds.surface);
    expect(dialog()).not.toHaveTextContent(why);
  });

  it('SAFETY: startet und übernimmt nichts, was eben erst erschienen ist', async () => {
    pressGuard.quietMs = 700;
    pressGuard.surpriseMs = 2000;
    vi.useFakeTimers();
    const pass = (milliseconds: number) => act(() => vi.advanceTimersByTimeAsync(milliseconds));
    const { show } = open();
    press(texts.kinds.surface);
    expect(button(texts.start)).toBeDisabled();
    await pass(750);
    expect(button(texts.start)).toBeEnabled();
    show(running('surface'));
    await pass(3000);
    show(withResult({ kind: 'surface', spot: { z: -130 } }));
    await pass(1900);
    expect(button(texts.apply)).toBeDisabled();
    await pass(150);
    expect(button(texts.apply)).toBeEnabled();
  });
});

describe('Während er fährt', () => {
  it('SAFETY: gibt es nichts zu drücken, wer ihn auch gestartet hat', () => {
    const { onClose, show } = open();
    show(running('bore'));
    expect(screen.getByRole('dialog', { name: texts.titles.bore })).toHaveTextContent(
      texts.running,
    );
    expect(screen.queryByRole('button')).not.toBeInTheDocument();
    // Esc hält an, das macht der Rahmen. Der Dialog bleibt, denn gleich steht da, was herauskam.
    fireEvent.keyDown(window, { key: 'Escape' });
    expect(onClose).not.toHaveBeenCalled();
  });

  it('nennt danach, warum es kein Ergebnis gibt, und behält die Wahl', async () => {
    const { onClose, show, sendCommand } = open();
    press(texts.kinds.edge);
    press('hinten');
    press(texts.start);
    await act(async () => undefined);
    show(running('edge'));
    show(withResult({ failure: 'Der Ablauf wurde angehalten.', spot: null }));
    expect(screen.getByRole('dialog', { name: texts.failed })).toHaveTextContent(
      'Der Ablauf wurde angehalten.',
    );
    expect(screen.queryByRole('button', { name: texts.apply })).not.toBeInTheDocument();
    press(texts.again);
    expect(button('hinten')).toHaveAttribute('aria-pressed', 'true');
    press(texts.start);
    await waitFor(() => expect(sendCommand).toHaveBeenCalledTimes(2));
    press(texts.back);
    press(de.dialog.close);
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});

describe('Ergebnis', () => {
  const zero = { x: 0, y: 0, z: 0, rotation_deg: 0 };
  const two: StatusFields['origins'] = {
    history_checksum: null,
    systems: [
      { wcs: 'g54', zero, program: 'oben.ngc' },
      { wcs: 'g55', zero, program: null },
    ],
  };

  it('SAFETY: wird erst mit dem Knopf ein Nullpunkt, in dem System, das er nennt', async () => {
    const { onClose, onZero, sendCommand, show } = open({ ...probeStatus, origins: two });
    show({
      ...withResult({ kind: 'corner_outside', spot: { x: 98.0163, y: 78.0161 } }),
      origins: two,
    });
    expect(screen.getByText('98,016 mm')).toBeInTheDocument();
    expect(screen.getByText('78,016 mm')).toBeInTheDocument();
    expect(sendCommand).not.toHaveBeenCalled();
    // Zwei Teile auf dem Tisch: Keines ist vorgewählt (B-176).
    expect(button(texts.apply)).toBeDisabled();
    press('G55');
    type('X ist dort (mm)', '-2,5');
    expect(dialog()).toHaveTextContent('in G55: X -2,5, Y 0. Nichts bewegt sich.');
    press(texts.apply);
    await waitFor(() =>
      expect(sendCommand).toHaveBeenCalledExactlyOnceWith('probe.apply', {
        result_id: 'result-1',
        wcs: 'g55',
        position_mm: { x: -2.5, y: 0 },
      }),
    );
    await waitFor(() => expect(onClose).toHaveBeenCalledTimes(1));
    expect(onZero).toHaveBeenCalledTimes(1);
  });

  it('nennt bei einer Bohrung auch den Durchmesser und nimmt nur Zahlen', () => {
    const { show } = open();
    show(withResult({ kind: 'bore', spot: { x: 190, y: 130 }, diameter_mm: 30.0021 }));
    expect(screen.getByText(texts.diameter).nextSibling).toHaveTextContent('30,002 mm');
    expect(button(texts.apply)).toBeEnabled();
    for (const text of ['', 'ab', '20000']) {
      type('Y ist dort (mm)', text);
      expect(button(texts.apply)).toBeDisabled();
      expect(dialog()).toHaveTextContent(de.setup.zeroNoNumber);
    }
  });

  it('SAFETY: lässt sich nicht übernehmen, solange etwas fährt oder das System unbekannt ist', () => {
    const { show } = open();
    const found = withResult();
    show({ ...found, activity: 'moving' });
    expect(button(texts.apply)).toBeDisabled();
    expect(dialog()).toHaveTextContent(de.setup.zeroNotNow);
    show({ ...found, origins: undefined });
    expect(button(texts.apply)).toBeDisabled();
    expect(dialog()).toHaveTextContent(de.setup.zeroUnknown);
  });

  it('sagt, warum das Übernehmen nicht ging, und bleibt offen', async () => {
    const { onClose, onZero, sendCommand, show } = open();
    show(withResult());
    sendCommand.mockResolvedValue(rejectedResponse('x', 'not_available', 'G54 ist gedreht.'));
    press(texts.apply);
    expect(await screen.findByText('G54 ist gedreht.')).toBeInTheDocument();
    expect([onClose, onZero].map((spy) => spy.mock.calls.length)).toEqual([0, 0]);
    expect(button(texts.apply)).toBeEnabled();
  });

  it('SAFETY: ein altes Ergebnis steht nicht von selbst da, ist aber noch zu holen', () => {
    open(withResult({ kind: 'surface', spot: { z: -130.0004 } }));
    expect(screen.queryByRole('button', { name: texts.apply })).not.toBeInTheDocument();
    press(/^Letztes Ergebnis: Oberfläche/);
    expect(screen.getByText('−130 mm')).toBeInTheDocument();
    cleanup();
    // Von einem Ablauf, den es hier nicht gibt, steht hier auch kein Ergebnis.
    open(withResult({ kind: 'tool_length', length_mm: 40, spot: null }));
    expect(screen.queryByRole('button', { name: /^Letztes Ergebnis/ })).not.toBeInTheDocument();
  });

  it('SAFETY: sagt, wenn es verfallen ist, bevor er es übernommen hat', () => {
    const { show } = open();
    show(withResult({ kind: 'bore', spot: { x: 190, y: 130 }, diameter_mm: 30 }));
    show(probeStatus);
    expect(dialog()).toHaveTextContent(texts.gone);
    expect(screen.queryByRole('button', { name: texts.apply })).not.toBeInTheDocument();
    expect(button(texts.start)).toBeEnabled();
  });

  it('vergleicht eine Länge mit der Tabelle und trägt nur sie ein', async () => {
    const { onSave, show } = open(withTool(1), ofTheTool);
    const found = withResult(
      { kind: 'tool_length', length_mm: 34.7503, spot: null, tool: 1 },
      withTool(1),
    );
    show(found);
    const facts = within(dialog()).getAllByRole('definition');
    expect(facts.map((fact) => fact.textContent)).toEqual(['34,75 mm', '35 mm', '−0,25 mm']);
    onSave.mockResolvedValueOnce('Die Werkzeugtabelle hat sich geändert.');
    press(texts.save);
    expect(await screen.findByText('Die Werkzeugtabelle hat sich geändert.')).toBeInTheDocument();
    expect(onSave).toHaveBeenLastCalledWith({ ...mill, length_mm: 34.7503 });
  });

  it('trägt bei der Kugel den Durchmesser ein, nicht die Länge', async () => {
    const { onSave, show } = open(probeStatus, ofTheTool);
    show(withResult({ kind: 'calibrate_tip', diameter_mm: 3.9702, spot: null }));
    expect(screen.getByText(texts.tip.replace('{tool}', '99')).nextSibling).toHaveTextContent(
      '3,97 mm',
    );
    press(texts.save);
    await waitFor(() => expect(onSave).toHaveBeenCalledWith({ ...probe, diameter_mm: 3.9702 }));
  });

  it('schreibt vor einen Unterschied nach oben ein Plus', () => {
    const { show } = open(probeStatus, ofTheTool);
    show(withResult({ kind: 'calibrate_length', length_mm: 35.2, spot: null }));
    expect(screen.getByText('+0,2 mm')).toBeInTheDocument();
    show(withResult({ kind: 'calibrate_length', length_mm: 35.0002, result_id: 'b', spot: null }));
    expect(screen.getByText('0 mm')).toBeInTheDocument();
  });

  it('SAFETY: trägt nichts ein, wenn das Werkzeug nicht in der Tabelle steht', () => {
    const { show } = open(withTool(1), ofTheTool);
    show(withResult({ kind: 'tool_length', length_mm: 40, spot: null, tool: 7 }, withTool(7)));
    expect(button(texts.save)).toBeDisabled();
  });

  it.each([
    [null, texts.setUp],
    [0.0032, 'Er liegt 0,003 mm höher als beim letzten Mal.'],
    [-1.5, 'Er liegt 1,5 mm tiefer als beim letzten Mal.'],
    [0.0002, texts.shifted.same],
  ])('sagt nach dem Einrichten, ob ihn jemand verrückt hat (%s)', (shift_mm, says) => {
    const { onClose, show } = open(withTool(1), ofTheTool);
    show(withResult({ kind: 'calibrate_toolsetter', shift_mm, spot: null, tool: 1 }, withTool(1)));
    expect(dialog()).toHaveTextContent(says);
    press(de.dialog.close);
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});
