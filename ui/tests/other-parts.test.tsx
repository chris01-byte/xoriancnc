import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { parseProgramCheck, type OtherPart, type ProgramCheck } from '../src/api/program-check';
import { StartDialog } from '../src/components/start-dialog';
import type { CommandSender } from '../src/features/setup/use-continuous-jog';
import { de } from '../src/i18n/de';
import { acceptedResponse, programCheck, rejectedResponse, withProgram } from './fixtures';

const at = (x_mm: number, y_mm: number) => [{ x_mm, y_mm }];
const halter: OtherPart = {
  number: 1,
  program: 'halter.ngc',
  wcs: 'g54',
  spots: at(60.4, 250),
  may_be_own: false,
};
const touched: OtherPart = { ...halter, number: 2, program: null, wcs: 'g56', spots: at(200, 150) };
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
  it('nennt jedes beim Namen und vergisst sie, wenn keines mehr da ist', async () => {
    // Bisher kam die Frage nach einem längst abgespannten Teil vor jedem Start wieder.
    open();
    await waitFor(() => expect(group()).toBeInTheDocument());
    expect(group()).toHaveTextContent('„halter.ngc“ in G54 steht noch da');
    expect(group()).toHaveTextContent('auf dem Tisch hinten links, bei Maschine X 60, Y 250');
    expect(group()).toHaveTextContent('In G56 genullt, steht noch da');
    expect(group()).toHaveTextContent('auf dem Tisch in der Mitte, bei Maschine X 200, Y 150');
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
    // Dieselbe Zeile stand danach leer da, darunter „Keines davon ist mehr da“. Noch einmal halten,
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

  it('SAFETY: nennt jeden Platz, wenn von einem Nullpunkt aus an zweien gefräst ist', async () => {
    // In der Mitte dazwischen ist nichts, und wer nur dort nachsah, hielt beide für weg.
    const spots = [...at(40, 20), ...at(350, 280)];
    known = [
      { ...halter, spots },
      { ...touched, spots },
    ];
    open();
    await waitFor(() => expect(group()).toBeInTheDocument());
    expect(mark(/^„halter\.ngc“ in G54, davon steht noch etwas da/)).not.toBeChecked();
    expect(mark(/^In G56 genullt, davon steht noch etwas da/)).not.toBeChecked();
    const text = group()!.textContent;
    expect(text).toContain('auf dem Tisch vorn links, bei Maschine X 40, Y 20');
    expect(text).toContain('auf dem Tisch hinten rechts, bei Maschine X 350, Y 280');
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
    ).map(([x, y], index) => ({ ...halter, number: index + 1, spots: at(x, y) }));
    open();
    await waitFor(() => expect(group()).toBeInTheDocument());
    const places = within(group()!)
      .getAllByText(/^auf dem Tisch/)
      .map((place) => /Tisch (.+),.*,/.exec(place.textContent)?.[1]);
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
      { ...halter, spots: [] },
      { ...halter, spots: [{ x_mm: 1 }] },
      { ...halter, may_be_own: null },
    ];
    for (const other_parts of [undefined, null, ...wrong.map((part) => [part])])
      expect(parseProgramCheck({ ...check, other_parts })).toBeNull();
  });
});
