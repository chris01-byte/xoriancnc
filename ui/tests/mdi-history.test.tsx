import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import type { CommandResponse } from '../src/api/protocol';
import { MdiPanel } from '../src/features/program/mdi-panel';
import { useMdi } from '../src/features/program/use-mdi';
import type { CommandSender } from '../src/features/setup/use-continuous-jog';
import { de } from '../src/i18n/de';
import { acceptedResponse, rejectedResponse } from './fixtures';

afterEach(cleanup);

/** Die Eingabe, wie die App sie zusammensetzt: Die Ansicht kommt und geht, der Zustand bleibt. */
function Mdi({
  canExecute = true,
  isShown = true,
  sendCommand,
}: {
  canExecute?: boolean;
  isShown?: boolean;
  sendCommand: CommandSender;
}) {
  const mdi = useMdi(sendCommand);
  return isShown ? <MdiPanel canExecute={canExecute} gcodes={[]} mdi={mdi} /> : null;
}

describe('MDI-Zeile', () => {
  const field = () => screen.getByRole('textbox', { name: de.program.mdiLabel });
  const execute = () => screen.getByRole('button', { name: de.program.mdiExecute });
  const enter = () => fireEvent.submit(field().closest('form')!);
  const type = (value: string) => fireEvent.change(field(), { target: { value } });

  /** Ein Service, der erst antwortet, wenn der Test es sagt. */
  function open(canExecute = true) {
    const answers: [(response: CommandResponse) => void, (reason: Error) => void][] = [];
    const sendCommand = vi.fn<CommandSender>(
      () => new Promise((...callbacks) => answers.push(callbacks)),
    );
    const rendered = render(<Mdi canExecute={canExecute} sendCommand={sendCommand} />);
    const changeView = () => {
      for (const isShown of [false, true]) {
        rendered.rerender(<Mdi canExecute isShown={isShown} sendCommand={sendCommand} />);
      }
    };
    const next = () => {
      expect(answers).not.toEqual([]); // Sonst ist keine Zeile unterwegs.
      return answers.shift()!;
    };
    const answer = (response: CommandResponse) => act(async () => next()[0](response));
    const lose = () => act(async () => next()[1](new Error('Verbindung weg')));
    return { answer, changeView, lose, sendCommand };
  }

  it('durchläuft mit den Pfeiltasten, was ausgeführt ist, auch nach einem Wechsel der Ansicht', async () => {
    const { answer, changeView } = open();
    for (const line of ['G0 X1', 'G1 X2 F100']) {
      type(line);
      enter();
      await answer(acceptedResponse('x'));
    }
    type('G0 Y');
    changeView();
    expect(field()).toHaveValue('G0 Y');
    for (const [key, line] of [
      ['ArrowUp', 'G1 X2 F100'],
      ['ArrowUp', 'G0 X1'],
      ['ArrowDown', 'G1 X2 F100'],
      ['ArrowDown', 'G0 Y'],
    ] as const) {
      fireEvent.keyDown(field(), { key });
      expect(field()).toHaveValue(line);
    }
  });

  it('SAFETY: weiß auch nach einem Wechsel der Ansicht, dass eine Zeile noch unterwegs ist', async () => {
    const { answer, changeView, sendCommand } = open();
    type('G91 G0 X10');
    enter();
    changeView();
    expect(field()).toHaveValue('G91 G0 X10');
    expect(execute()).toBeDisabled();
    enter();
    expect(sendCommand).toHaveBeenCalledTimes(1);
    await answer(acceptedResponse('x'));
    expect(field()).toHaveValue('');
  });

  it('SAFETY: führt keine zweite aus, solange die erste noch unterwegs ist', async () => {
    // Auf einer langsamen Leitung fuhr „G91 G0 X10“ mehrmals.
    const { answer, sendCommand } = open();
    type('G91 G0 X10');
    enter();
    expect(execute()).toBeDisabled();
    enter();
    enter();
    expect(sendCommand).toHaveBeenCalledExactlyOnceWith('mdi.execute', { line: 'G91 G0 X10' });

    await answer(rejectedResponse('x', 'busy'));
    expect(field()).toHaveValue('G91 G0 X10');
    expect(execute()).toBeEnabled();
    enter();
    await answer(acceptedResponse('x'));
    expect(sendCommand).toHaveBeenCalledTimes(2);
    expect(field()).toHaveValue('');
  });

  it('SAFETY: führt auch mit der Eingabetaste nichts aus, was gesperrt ist', () => {
    const { sendCommand } = open(false);
    type('G0 X1');
    enter();
    expect(sendCommand).not.toHaveBeenCalled();
  });

  it('SAFETY: sagt, wenn niemand weiß, ob eine Zeile schon gefahren ist', async () => {
    // Die Verbindung riss ab, X fuhr trotzdem. Danach stand die Zeile da wie neu, und Enter fuhr noch
    // einmal 10 mm.
    const { answer, lose, sendCommand } = open();
    const warning = () => screen.queryByRole('alert');
    type('G91 G0 X10');
    enter();
    expect(warning()).not.toBeInTheDocument();
    await lose();
    expect(warning()).toHaveTextContent(de.program.mdiUnclear);
    expect(field()).toHaveValue('G91 G0 X10');
    // Es gilt nur für diese Zeile.
    type('G91 G0 X1');
    expect(warning()).not.toBeInTheDocument();
    type('G91 G0 X10');
    expect(warning()).toBeInTheDocument();
    // Dass der zweite Versuch abgelehnt ist, sagt nichts über den ersten.
    enter();
    await answer(rejectedResponse('x', 'busy'));
    expect(warning()).toBeInTheDocument();
    enter();
    await answer(acceptedResponse('x'));
    expect(sendCommand).toHaveBeenCalledTimes(3);
    type('G91 G0 X10');
    expect(warning()).not.toBeInTheDocument();
  });

  it('lässt stehen, was jemand schon weitertippt', async () => {
    const { answer } = open();
    type('G0 X1');
    enter();
    type('G0 X2');
    await answer(acceptedResponse('x'));
    expect(field()).toHaveValue('G0 X2');
  });
});
