import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import type { CommandResponse } from '../src/api/protocol';
import { MdiPanel } from '../src/features/program/mdi-panel';
import { useMdiHistory } from '../src/features/program/use-mdi-history';
import type { CommandSender } from '../src/features/setup/use-continuous-jog';
import { de } from '../src/i18n/de';
import { acceptedResponse, rejectedResponse } from './fixtures';

afterEach(cleanup);

function HistoryHarness() {
  const history = useMdiHistory();
  return (
    <>
      <input
        aria-label={de.program.mdi}
        onChange={(event) => history.updateValue(event.currentTarget.value)}
        onKeyDown={history.onKeyDown}
        value={history.value}
      />
      <button onClick={() => history.record(history.value)} type="button">
        {de.program.mdiExecute}
      </button>
    </>
  );
}

describe('useMdiHistory', () => {
  it('durchläuft bestätigte MDI-Zeilen mit den Pfeiltasten', () => {
    render(<HistoryHarness />);
    const input = screen.getByLabelText(de.program.mdi);

    fireEvent.change(input, { target: { value: 'G0 X1' } });
    fireEvent.click(screen.getByRole('button'));
    fireEvent.change(input, { target: { value: 'G1 X2 F100' } });
    fireEvent.click(screen.getByRole('button'));

    fireEvent.keyDown(input, { key: 'ArrowUp' });
    expect(input).toHaveValue('G1 X2 F100');
    fireEvent.keyDown(input, { key: 'ArrowUp' });
    expect(input).toHaveValue('G0 X1');
    fireEvent.keyDown(input, { key: 'ArrowDown' });
    expect(input).toHaveValue('G1 X2 F100');
  });
});

describe('MDI-Zeile', () => {
  const field = () => screen.getByRole('textbox', { name: de.program.mdiLabel });
  const execute = () => screen.getByRole('button', { name: de.program.mdiExecute });
  const enter = () => fireEvent.submit(field().closest('form')!);
  const type = (value: string) => fireEvent.change(field(), { target: { value } });

  /** Ein Service, der erst antwortet, wenn der Test es sagt. */
  function open(canExecute = true) {
    const answers: ((response: CommandResponse) => void)[] = [];
    const sendCommand = vi.fn<CommandSender>(() => new Promise((done) => answers.push(done)));
    render(<MdiPanel canExecute={canExecute} gcodes={[]} sendCommand={sendCommand} />);
    const answer = (response: CommandResponse) => act(async () => answers.shift()!(response));
    return { answer, sendCommand };
  }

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

  it('lässt stehen, was jemand schon weitertippt', async () => {
    const { answer } = open();
    type('G0 X1');
    enter();
    type('G0 X2');
    await answer(acceptedResponse('x'));
    expect(field()).toHaveValue('G0 X2');
  });
});
