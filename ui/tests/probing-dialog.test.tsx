import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import type {
  CommandResponse,
  ProbingKind,
  ProbingResult,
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
function open(
  status: StatusData | null = probeStatus,
  kinds: readonly string[] = atThePart,
  tools = [mill, faceMill, probe],
) {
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
      tools={tools}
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
const running = (
  kind: ProbingKind,
  directions: StatusFields['probing']['directions'] = {},
): StatusFields => ({
  ...probeStatus,
  activity: 'probing',
  probing: { ...probeStatus.probing, directions, running: kind },
});

/** Wohin die Pfeile in dieser Skizze zeigen, etwa „x plus“. Im Bild zählt Y nach unten. */
function arrowsOf(sketch: Element | null): string[] {
  const numbers = (path: Element) =>
    (path.getAttribute('d') ?? '').match(/-?[\d.]+/g)?.map(Number) ?? [];
  return [...(sketch?.querySelectorAll('.sketch__way') ?? [])].map((way) => {
    const [fromX = 0, fromY = 0, toX = 0, toY = 0] = numbers(way);
    const [x, y] = [toX - fromX, fromY - toY];
    return Math.abs(x) > Math.abs(y)
      ? `x ${x > 0 ? 'plus' : 'minus'}`
      : `y ${y > 0 ? 'plus' : 'minus'}`;
  });
}
const sketchOf = (place: Element) => place.querySelector('.sketch');
/** Auf welcher Seite der Mitte etwas gezeichnet ist: 1 rechts, -1 links, 0 in der Mitte. */
function sideOf(sketch: Element | null, name: string): number {
  const [x = 0] = (sketch?.querySelector(name)?.getAttribute('d') ?? '')
    .replace(/^M/, '')
    .match(/^-?[\d.]+/)
    ?.map(Number) ?? [NaN];
  return Math.sign(Math.trunc(x / 14)) || 0;
}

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
    // SAFETY: Was die Skizze auf der Taste zeigt, ist auch, was er tut.
    expect(arrowsOf(sketchOf(button(side)))).toEqual([`${params.axis} ${params.direction}`]);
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
    expect(dialog()).toHaveTextContent(texts.why.chooseCorner[kind]);
    press(corner);
    expect(button(corner)).toHaveAttribute('aria-pressed', 'true');
    expect(arrowsOf(sketchOf(button(corner)))).toEqual([`x ${x}`, `y ${y}`]);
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
    expect(field(texts.distance.unknown)).toBeInTheDocument();
    press('hinten links');
    expect(field(texts.distance.minus)).toBeInTheDocument();
    press('vorn links');
    for (const [text, isFine] of [
      ['1,9', false],
      ['2', true],
      ['12,5', true],
      ['100', true],
      ['101', false],
      ['', false],
    ] as const) {
      type(texts.distance.plus, text);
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

  it.each([
    ['tool_length', 'T1 messen', 'Gemessen wird T1 (Schaftfräser), laut Tabelle 35 mm lang.'],
    ['calibrate_toolsetter', 'Mit T1 einrichten', 'Eingerichtet wird mit T1 (Schaftfräser).'],
  ] as const)(
    'SAFETY: %s nennt das Werkzeug, das laut Steuerung steckt',
    async (kind, start, says) => {
      const { sendCommand } = open(withTool(1), ofTheTool);
      press(texts.kinds[kind]);
      expect(dialog()).toHaveTextContent(says);
      expect(dialog()).toHaveTextContent(/steckt es wirklich\?/i);
      press(start);
      await waitFor(() => expect(sendCommand).toHaveBeenCalledWith(`probe.${kind}`, { tool: 1 }));
    },
  );

  it('nennt, wie weit er sucht, und zeichnet, wen er misst', () => {
    open(probeStatus, [...atThePart, ...ofTheTool]);
    for (const kind of ['surface', 'bore', 'calibrate_length', 'calibrate_tip'] as const) {
      press(texts.kinds[kind]);
      expect(dialog()).toHaveTextContent('höchstens 50 mm weit');
      const sketch = sketchOf(dialog());
      expect(arrowsOf(sketch)).toEqual(
        kind === 'surface' || kind === 'calibrate_length'
          ? ['y minus']
          : ['x plus', 'x minus', 'y plus', 'y minus'],
      );
      // Nur beim Messen von Werkzeugen steht der Messtaster im Bild.
      expect(sketch?.querySelector('.sketch__plate, .sketch__chosen')).toBeNull();
      press(texts.back);
    }
  });

  it('SAFETY: die Richtung vom letzten Mal ist beim nächsten Ablauf nicht vorgewählt', () => {
    open();
    press(texts.kinds.edge);
    press('links');
    press(texts.back);
    press(texts.kinds.edge);
    expect(screen.queryByRole('button', { pressed: true })).not.toBeInTheDocument();
    expect(button(texts.start)).toBeDisabled();
  });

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
      'niemand weiß, wo er steht',
      'edge',
      { ...probeStatus, position: undefined },
      texts.why.noPosition,
    ],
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
    const start = button(new RegExp(`^(${texts.start}|${texts.startMeasuring}|T\\d+ messen)$`));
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
    expect(dialog()).toHaveTextContent('Es steht mit 35 mm in der Tabelle.');
    expect(button('Mit T1 einrichten')).toBeEnabled();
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

  const tick = () => fireEvent.click(screen.getByRole('checkbox', { name: texts.toothIsThere }));

  it.each(['tool_length', 'calibrate_toolsetter'] as const)(
    'SAFETY: %s fragt bei einem breiten Werkzeug, wo es am tiefsten ist',
    async (kind) => {
      const start = kind === 'tool_length' ? 'T3 messen' : 'Mit T3 einrichten';
      const { sendCommand } = open(withTool(3), ofTheTool);
      press(texts.kinds[kind]);
      // Nichts ist vorgewählt: Mit der falschen Antwort käme es zu kurz heraus (B-366).
      expect(dialog()).toHaveTextContent('T3 ist breiter als die Tastfläche.');
      expect(screen.queryByRole('button', { pressed: true })).not.toBeInTheDocument();
      expect(button(start)).toBeDisabled();
      expect(dialog()).toHaveTextContent(texts.why.chooseLowest);
      expect(sideOf(sketchOf(button(texts.lowest.center)), '.sketch__probe')).toBe(0);
      press(texts.lowest.center);
      expect(screen.queryByRole('checkbox')).not.toBeInTheDocument();
      press(start);
      await waitFor(() =>
        expect(sendCommand).toHaveBeenCalledWith(`probe.${kind}`, {
          tool: 3,
          lowest_point: 'center',
        }),
      );
    },
  );

  it.each([
    ['plus', 'rechts', 1],
    ['minus', 'links', -1],
  ] as const)(
    'SAFETY: misst an einer Schneide erst, wenn sie richtig steht (%s)',
    async (tooth_direction, side, sign) => {
      const setter = { ...toolsetter, tooth_direction } as typeof toolsetter;
      const { sendCommand } = open(feeling({ toolsetter: setter }, withTool(3)), ofTheTool);
      press(texts.kinds.tool_length);
      expect(sideOf(sketchOf(button(texts.lowest.edge)), '.sketch__probe')).toBe(sign);
      press(texts.lowest.edge);
      expect(dialog()).toHaveTextContent(`bis eine Schneide genau nach ${side} zeigt`);
      expect(button('T3 messen')).toBeDisabled();
      // Über der Taste steht, was fehlt, und nicht, dass die Achsen gleich fahren.
      expect(screen.getByRole('status')).toHaveTextContent(`Zuerst eine Schneide nach ${side}`);
      tick();
      expect(button('T3 messen')).toBeEnabled();
      tick();
      expect(button('T3 messen')).toBeDisabled();
      tick();
      press('T3 messen');
      await waitFor(() =>
        expect(sendCommand).toHaveBeenCalledWith('probe.tool_length', {
          tool: 3,
          lowest_point: 'edge',
        }),
      );
    },
  );

  it('SAFETY: was er zu einem Werkzeug gesagt hat, gilt für kein anderes', () => {
    const other = { ...faceMill, tool: 4, pocket: 4 };
    const { show } = open(withTool(3), ofTheTool, [mill, faceMill, other, probe]);
    press(texts.kinds.tool_length);
    press(texts.lowest.edge);
    tick();
    expect(button('T3 messen')).toBeEnabled();
    show(withTool(4));
    expect(button('T4 messen')).toBeDisabled();
    expect(screen.queryByRole('button', { pressed: true })).not.toBeInTheDocument();
    // Zurück bei T3 hat jemand die Spindel vielleicht gedreht.
    press(texts.lowest.center);
    show(withTool(3));
    expect(button('T3 messen')).toBeDisabled();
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
    // SAFETY: Der zweite Druck eines Doppelklicks träfe schon die Taste, die dann dort liegt. So
    // war „links“ gewählt, ohne dass es jemand gelesen hatte.
    expect(button(texts.kinds.edge)).toBeDisabled();
    await pass(750);
    press(texts.kinds.edge);
    expect(button('links')).toBeDisabled();
    expect(button(texts.back)).toBeDisabled();
    await pass(750);
    press('links');
    // Auch wer schnell zweimal drückt, hat die Warnung darüber noch nicht gelesen.
    expect(button(texts.start)).toBeDisabled();
    await pass(650);
    expect(button(texts.start)).toBeDisabled();
    await pass(100);
    expect(button(texts.start)).toBeEnabled();
    press(texts.back);
    await pass(750);
    press(texts.kinds.surface);
    expect(button(texts.start)).toBeDisabled();
    await pass(1500);
    expect(button(texts.start)).toBeEnabled();
    show(running('surface'));
    await pass(3000);
    show(withResult({ kind: 'surface', spot: { z: -130 } }));
    await pass(1900);
    expect(button(texts.apply)).toBeDisabled();
    await pass(150);
    expect(button(texts.apply)).toBeEnabled();
    // SAFETY: Verfällt es jetzt, liegt dort keine Taste, die etwas in Gang setzt (B-370).
    show(probeStatus);
    expect(screen.queryByRole('button', { name: texts.start })).not.toBeInTheDocument();
    expect(button(texts.again)).toBeDisabled();
    await pass(1900);
    expect(button(texts.again)).toBeDisabled();
    await pass(150);
    expect(button(texts.again)).toBeEnabled();
  });
});

describe('Ein anderes Werkzeug, während der Dialog offen ist', () => {
  it('SAFETY: gibt die Taste erst wieder frei, wenn jemand es gelesen haben kann', async () => {
    pressGuard.quietMs = 700;
    pressGuard.surpriseMs = 2000;
    vi.useFakeTimers();
    const pass = (milliseconds: number) => act(() => vi.advanceTimersByTimeAsync(milliseconds));
    const { show } = open(withTool(1), ofTheTool);
    await pass(750);
    press(texts.kinds.tool_length);
    await pass(3000);
    expect(button('T1 messen')).toBeEnabled();
    // Ein zweites Gerät nennt eben T2. Der Finger ist schon unterwegs und meint T1.
    show(withTool(2));
    expect(button('T2 messen')).toBeDisabled();
    await pass(1900);
    expect(button('T2 messen')).toBeDisabled();
    await pass(150);
    expect(button('T2 messen')).toBeEnabled();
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
    expect(arrowsOf(sketchOf(dialog()))).toHaveLength(4);
    // Esc hält an, das macht der Rahmen. Der Dialog bleibt, denn gleich steht da, was herauskam.
    fireEvent.keyDown(window, { key: 'Escape' });
    expect(onClose).not.toHaveBeenCalled();
  });

  it.each([
    ['edge', { x: 'minus' }, ['x minus']],
    ['edge', { y: 'plus' }, ['y plus']],
    ['corner_outside', { x: 'minus', y: 'plus' }, ['x minus', 'y plus']],
    ['corner_inside', { x: 'plus', y: 'minus' }, ['x plus', 'y minus']],
    // Niemand weiß, wohin. Ein Pfeil nach rechts wäre geraten.
    ['edge', {}, null],
    ['corner_outside', { x: 'minus' }, null],
  ] as const)('SAFETY: zeigt die Skizze, wohin er wirklich fährt (%s %o)', (kind, to, arrows) => {
    const { show } = open();
    press(texts.kinds.edge);
    press('rechts');
    show(running(kind, to));
    const sketch = sketchOf(dialog());
    if (arrows === null) expect(sketch).toBeNull();
    else expect(arrowsOf(sketch)).toEqual(arrows);
  });

  it('SAFETY: zeigt auch beim Messen die Schneide auf der richtigen Seite', () => {
    const { show } = open(withTool(3), ofTheTool);
    show(running('tool_length', { x: 'minus' }));
    expect(sideOf(sketchOf(dialog()), '.sketch__probe')).toBe(-1);
    show(running('tool_length'));
    expect(sketchOf(dialog())?.querySelector('.sketch__probe')).toBeNull();
  });

  it('SAFETY: sagt nach „Stopp“, dass der Taster noch gegen etwas drückt', () => {
    const { show } = open();
    const stopped = withResult({ failure: 'Der Ablauf wurde angehalten.', spot: null });
    show({ ...stopped, probing: { ...stopped.probing, touching: 'probe' } });
    expect(dialog()).toHaveTextContent(texts.touches.probe);
    show(stopped);
    expect(dialog()).not.toHaveTextContent(texts.touches.probe);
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
    expect(screen.getByText('X in der Maschine').nextSibling).toHaveTextContent('98,016 mm');
    expect(screen.getByText('Y in der Maschine').nextSibling).toHaveTextContent('78,016 mm');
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

  it.each([
    ['eine Stelle', { kind: 'bore', spot: { x: 190, y: 130 }, diameter_mm: 30 }, atThePart],
    ['eine Länge', { kind: 'calibrate_length', length_mm: 35.2, spot: null }, ofTheTool],
  ] as const)(
    'SAFETY: bleibt %s stehen, die nicht mehr gilt, ist nichts mehr zu übernehmen',
    (_case, found, kinds) => {
      const { sendCommand, show } = open(probeStatus, kinds);
      show(withResult(found as Partial<ProbingResult>));
      const facts = within(dialog()).getAllByRole('definition').length;
      show(probeStatus);
      expect(dialog()).toHaveTextContent(texts.gone);
      expect(within(dialog()).getAllByRole('definition')).toHaveLength(facts);
      for (const name of [texts.apply, texts.save, texts.start]) {
        expect(screen.queryByRole('button', { name })).not.toBeInTheDocument();
      }
      press(texts.again);
      expect(button(texts.start)).toBeEnabled();
      expect(dialog()).not.toHaveTextContent(texts.gone);
      expect(sendCommand).not.toHaveBeenCalled();
    },
  );

  it('sagt nicht, es gelte nicht mehr, während er es gerade übernimmt', async () => {
    const { onClose, sendCommand, show } = open();
    let answer: (response: CommandResponse) => void = () => undefined;
    let fail: () => void = () => undefined;
    sendCommand.mockImplementation(
      () =>
        new Promise((resolve, reject) => {
          [answer, fail] = [resolve, () => reject(new Error('weg'))];
        }),
    );
    show(withResult());
    press(texts.apply);
    // Im Status steht schon, dass es erledigt ist, die Antwort fehlt noch.
    show(probeStatus);
    expect(dialog()).not.toHaveTextContent(texts.gone);
    expect(button(texts.apply)).toBeDisabled();
    await act(async () => fail());
    expect(dialog()).toHaveTextContent(de.localErrors.connectionLost);
    expect(dialog()).not.toHaveTextContent(texts.gone);
    cleanup();
    const second = open();
    second.sendCommand.mockImplementation(sendCommand);
    second.show(withResult());
    press(texts.apply);
    second.show(probeStatus);
    await act(async () => answer(acceptedResponse('x')));
    expect(second.onClose).toHaveBeenCalledTimes(1);
    expect(onClose).not.toHaveBeenCalled();
  });

  it('SAFETY: nennt bei einer Kante die Achse, denn es gibt immer nur ein Ergebnis', () => {
    open(withResult({ spot: { y: 78 } }));
    expect(button(/^Letztes Ergebnis: Kante in Y/)).toBeInTheDocument();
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
