import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { parseProgramCheck, type OtherPart, type ProgramCheck } from '../src/api/program-check';
import { StartDialog } from '../src/components/start-dialog';
import type { CommandSender } from '../src/features/setup/use-continuous-jog';
import { de } from '../src/i18n/de';
import { acceptedResponse, programCheck, rejectedResponse, withProgram } from './fixtures';

/** Ein Bereich: von 30 mm davor bis 30 mm dahinter. */
const at = (x: number, y: number): OtherPart['region'] => ({
  x: { min_mm: x - 30, max_mm: x + 30 },
  y: { min_mm: y - 30, max_mm: y + 30 },
});
const halter: OtherPart = {
  number: 1,
  program: 'halter.ngc',
  wcs: 'g54',
  region: at(60.4, 250),
  may_be_own: false,
};
const touched: OtherPart = {
  ...halter,
  number: 2,
  program: null,
  wcs: 'g56',
  region: at(200, 150),
};
const range = { min_mm: 0, max_mm: 1, travel_min_mm: 0 };
/** Ein Tisch von 400 × 300 mm. */
const axes: ProgramCheck['axes'] = {
  x: { ...range, travel_max_mm: 400 },
  y: { ...range, travel_max_mm: 300 },
  z: { ...range, travel_max_mm: 120 },
};
const low = {
  code: 'low_start',
  severity: 'confirm',
  message: 'Hier fährt es über eine Stelle, an der zuletzt „halter.ngc“ gefräst hat (G54).',
  line: 3,
} as const;

let sendCommand: ReturnType<typeof vi.fn<CommandSender>>;
/** Was der Service noch auf dem Tisch vermutet. */
let known: OtherPart[];
/** Warum er gerade nichts vergessen kann. Leer: Die Verbindung ist weg. */
let refusal: string | null;
let checks: number;

beforeEach(() => {
  known = [halter, touched];
  refusal = null;
  checks = 0;
  sendCommand = vi.fn<CommandSender>().mockImplementation(async (action, params) => {
    if (action === 'program.check') {
      checks += 1;
      const findings = known.length === 0 ? [] : [low];
      const answer = { axes, check_id: `check-${checks}`, findings, other_parts: known };
      return { ...acceptedResponse('check'), data: { ...programCheck, ...answer } };
    }
    if (action !== 'program.forget_parts') return acceptedResponse('start');
    if (refusal === '') throw new Error();
    if (refusal !== null) return rejectedResponse('forget', 'check_outdated', refusal);
    const gone = (params as { parts: number[] }).parts;
    // Nach jeder Prüfung zählt der Service von vorn.
    known = known
      .filter(({ number }) => !gone.includes(number))
      .map((part, index) => ({ ...part, number: index + 1 }));
    return acceptedResponse('forget');
  });
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

const open = () =>
  render(
    <StartDialog
      canStart
      onClose={vi.fn()}
      program={withProgram().program}
      sendCommand={sendCommand}
    />,
  );
const group = () => screen.queryByRole('group', { name: de.start.otherParts });
const key = (name: string) => within(group()!).getByRole('button', { name: new RegExp(name) });
const mark = (name: RegExp) => within(group()!).getByRole('checkbox', { name });
const forgotten = () =>
  sendCommand.mock.calls
    .filter(([action]) => action === 'program.forget_parts')
    .map(([, params]) => params);

/** Hält den Knopf so lange. Vorher war er zu lesen. */
async function hold(name: string, milliseconds = 1100) {
  await waitFor(() => expect(key(name)).toBeEnabled());
  const button = key(name);
  button.getBoundingClientRect = () => new DOMRect(0, 0, 100, 50);
  vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval', 'performance'] });
  fireEvent.pointerDown(button, { button: 0, clientX: 5, clientY: 5, isPrimary: true });
  for (let past = 0; past < milliseconds; past += 50) act(() => vi.advanceTimersByTime(50));
  fireEvent.pointerUp(window);
  vi.useRealTimers();
  await act(async () => undefined);
}

describe('Frühere Teile im Startdialog', () => {
  it('nennt jeden Bereich und vergisst sie, wenn dort keines mehr steht', async () => {
    // Bisher kam die Frage nach einem längst abgespannten Teil vor jedem Start wieder.
    open();
    await waitFor(() => expect(group()).toBeInTheDocument());
    // Auf ganze Millimeter, nach außen gerundet.
    expect(group()).toHaveTextContent('Hier steht noch eines: Maschine X 30 bis 91, Y 220 bis 280');
    expect(group()).toHaveTextContent('auf dem Tisch hinten links, zuletzt „halter.ngc“ in G54');
    expect(group()).toHaveTextContent('Hier steht noch eines: Maschine X 170 bis 230, Y 120 bis');
    expect(group()).toHaveTextContent('auf dem Tisch in der Mitte, zuletzt in G56 genullt');
    expect(screen.getByRole('button', { name: de.start.confirm.normal })).toBeDisabled();
    // Erst wenn es zu lesen war.
    expect(key(de.start.allGone)).toBeDisabled();
    await hold(de.start.allGone);
    expect(forgotten()).toEqual([{ check_id: 'check-1', parts: [1, 2] }]);
    // Danach prüft der Service noch einmal, und niemand fragt mehr danach.
    await waitFor(() => expect(checks).toBe(2));
    await waitFor(() => expect(group()).not.toBeInTheDocument());
    const start = screen.getByRole('button', { name: de.start.confirm.normal });
    await waitFor(() => expect(start).toBeEnabled());
  });

  it('SAFETY: behält, was jemand als noch vorhanden ankreuzt', async () => {
    open();
    await waitFor(() => expect(group()).toBeInTheDocument());
    // Vorgewählt ist nichts, und der Haken ist die harmlose Seite.
    expect(mark(/halter/)).not.toBeChecked();
    fireEvent.click(mark(/halter/));
    expect(within(group()!).queryByText(de.start.allGone)).not.toBeInTheDocument();
    await hold(de.start.othersGone);
    expect(forgotten()).toEqual([{ check_id: 'check-1', parts: [2] }]);
    await waitFor(() => expect(checks).toBe(2));
    await waitFor(() => expect(group()).not.toHaveTextContent('G56'));
    // Dieselbe Zeile stand danach leer da, darunter „Hier steht keines mehr“. Noch einmal halten,
    // und das Teil, das dasteht, war vergessen.
    expect(mark(/halter/)).toBeChecked();
    const rest = key(de.start.othersGone);
    await act(async () => new Promise((done) => setTimeout(done, 900)));
    expect(rest).toBeDisabled();
  });

  it('SAFETY: kreuzt von sich aus an, woran dieses Programm vielleicht weiterarbeitet', async () => {
    // In der Liste steht „op10“, und gleich läuft „op20“ am selben Teil. Wer nur den Namen las, hielt
    // es für weg, und „op20“ fuhr ohne Frage hinein.
    known = [{ ...halter, program: 'op10.ngc', may_be_own: true }, touched];
    open();
    await waitFor(() => expect(group()).toBeInTheDocument());
    expect(mark(/op10/)).toBeChecked();
    expect(mark(/op10/)).toHaveAccessibleName(expect.stringContaining(de.start.mayBeOwn));
    expect(mark(/G56/)).not.toBeChecked();
    expect(mark(/G56/)).not.toHaveAccessibleName(expect.stringContaining(de.start.mayBeOwn));
    await hold(de.start.othersGone);
    expect(forgotten()).toEqual([{ check_id: 'check-1', parts: [2] }]);
    await waitFor(() => expect(checks).toBe(2));
    await waitFor(() => expect(group()).not.toHaveTextContent('G56'));
    expect(mark(/op10/)).toBeChecked();
    // Auf einem großen Tisch lag dort meist das vorige. Dann nimmt er den Haken weg.
    fireEvent.click(mark(/op10/));
    await hold(de.start.allGone);
    expect(forgotten().at(-1)).toEqual({ check_id: 'check-2', parts: [1] });
    await waitFor(() => expect(group()).not.toBeInTheDocument());
  });

  it('SAFETY: fragt nach der ganzen Reihe und nicht nur nach ihrer Mitte', async () => {
    // Das mittlere von drei Teilen ist weg. Wer nur dort nachsah, ließ auch die beiden daneben
    // vergessen, und das Werkzeug fuhr ohne Frage in das linke.
    known = [
      { ...halter, region: { x: { min_mm: 6, max_mm: 374 }, y: { min_mm: 0, max_mm: 120 } } },
      { ...touched, region: { x: { min_mm: 340, max_mm: 400 }, y: { min_mm: 10, max_mm: 290 } } },
    ];
    open();
    await waitFor(() => expect(group()).toBeInTheDocument());
    expect(
      mark(/X 6 bis 374, Y 0 bis 120.*auf dem Tisch vorn von links bis rechts,/),
    ).toBeVisible();
    expect(
      mark(/X 340 bis 400, Y 10 bis 290.*auf dem Tisch von vorn bis hinten rechts,/),
    ).toBeVisible();
  });

  it('SAFETY: sagt bei Teilen, die gleich heißen, welches welches ist', async () => {
    // Mancher nennt jedes „1001.nc“ und nimmt immer G54.
    known = (
      [
        [40, 20],
        [350, 20],
        [200, 20],
        [350, 150],
      ] as const
    ).map(([x, y], index) => ({ ...halter, number: index + 1, region: at(x, y) }));
    open();
    await waitFor(() => expect(group()).toBeInTheDocument());
    const places = within(group()!)
      .getAllByText(/^auf dem Tisch/)
      .map((place) => /Tisch (.+), zuletzt/.exec(place.textContent)?.[1]);
    expect(places).toEqual(['vorn links', 'vorn rechts', 'vorn', 'rechts']);
    fireEvent.click(mark(/vorn rechts/));
    await hold(de.start.othersGone);
    expect(forgotten()).toEqual([{ check_id: 'check-1', parts: [1, 3, 4] }]);
  });

  it('bietet nichts an, wenn alle noch dastehen', async () => {
    open();
    await waitFor(() => expect(group()).toBeInTheDocument());
    fireEvent.click(mark(/halter/));
    fireEvent.click(mark(/G56/));
    await waitFor(() => expect(key(de.start.othersGone)).toBeDisabled());
    fireEvent.click(mark(/G56/));
    await waitFor(() => expect(key(de.start.othersGone)).toBeEnabled());
  });

  it('SAFETY: vergisst nichts auf einen kurzen Druck', async () => {
    open();
    await waitFor(() => expect(group()).toBeInTheDocument());
    await hold(de.start.allGone, 600);
    expect(forgotten()).toEqual([]);
    fireEvent.click(key(de.start.allGone));
    fireEvent.keyDown(key(de.start.allGone), { key: 'Enter' });
    expect(forgotten()).toEqual([]);
  });

  it.each([
    ['der Service es ablehnt', 'Die Prüfung ist überholt.', 'Die Prüfung ist überholt.'],
    ['die Verbindung weg ist', '', de.localErrors.connectionLost],
  ])('sagt, wenn es nicht ging, weil %s, und fragt danach wieder', async (_, why, message) => {
    refusal = why;
    open();
    await waitFor(() => expect(group()).toBeInTheDocument());
    await hold(de.start.allGone);
    expect(await screen.findByRole('alert')).toHaveTextContent(message);
    // Was er eben bestätigt hätte, gilt nicht mehr.
    expect(group()).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: de.start.checkAgain }));
    await waitFor(() => expect(group()).toHaveTextContent('halter.ngc'));
  });

  it('SAFETY: kommt ohne sie nicht durch, wenn die Antwort sie nicht nennt', () => {
    const check: ProgramCheck = { ...programCheck, other_parts: [halter] };
    const wrong = [
      {},
      { ...halter, wcs: 'g60' },
      { ...halter, number: null },
      { ...halter, region: null },
      { ...halter, region: { x: touched.region.x } },
      { ...halter, region: { ...halter.region, y: { min_mm: 1 } } },
      { ...halter, may_be_own: null },
    ];
    for (const other_parts of [undefined, null, ...wrong.map((part) => [part])])
      expect(parseProgramCheck({ ...check, other_parts })).toBeNull();
  });
});
