import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { parseProgramCheck, type OtherPart, type ProgramCheck } from '../src/api/program-check';
import { StartDialog } from '../src/components/start-dialog';
import type { CommandSender } from '../src/features/setup/use-continuous-jog';
import { de } from '../src/i18n/de';
import { acceptedResponse, programCheck, rejectedResponse, withProgram } from './fixtures';

const halter: OtherPart = { program: 'halter.ngc', wcs: 'g54' };
const touched: OtherPart = { program: null, wcs: 'g56' };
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
      const answer = { check_id: `check-${checks}`, findings, other_parts: known };
      return { ...acceptedResponse('check'), data: { ...programCheck, ...answer } };
    }
    if (action !== 'program.forget_parts') return acceptedResponse('start');
    if (refusal === '') throw new Error();
    if (refusal !== null) return rejectedResponse('forget', 'check_outdated', refusal);
    const gone = (params as { parts: OtherPart[] }).parts.map((part) => JSON.stringify(part));
    known = known.filter((part) => !gone.includes(JSON.stringify(part)));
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
    expect(group()).toHaveTextContent('In G56 genullt, steht noch da');
    expect(screen.getByRole('button', { name: de.start.confirm.normal })).toBeDisabled();
    // Erst wenn es zu lesen war.
    expect(key(de.start.allGone)).toBeDisabled();
    await hold(de.start.allGone);
    expect(forgotten()).toEqual([{ check_id: 'check-1', parts: [halter, touched] }]);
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
    expect(forgotten()).toEqual([{ check_id: 'check-1', parts: [touched] }]);
    await waitFor(() => expect(checks).toBe(2));
    await waitFor(() => expect(group()).not.toHaveTextContent('G56'));
    // Die neue Liste beginnt von vorn.
    expect(mark(/halter/)).not.toBeChecked();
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
    expect(parseProgramCheck(check)).toEqual(check);
    for (const other_parts of [
      undefined,
      null,
      [{}],
      [{ ...halter, wcs: 'g60' }],
      [{ wcs: 'g54' }],
    ])
      expect(parseProgramCheck({ ...check, other_parts })).toBeNull();
  });
});
