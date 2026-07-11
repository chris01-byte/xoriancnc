import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { useMdiHistory } from '../src/features/program/use-mdi-history';
import { de } from '../src/i18n/de';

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
