import { render, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { ProgramSource } from '../src/views/program-view';

describe('ProgramSource', () => {
  it('markiert ausschließlich die aktuelle Service-Zeile', () => {
    const { container } = render(
      <ProgramSource activeLine={2} source={'G0 X0\nG1 X10 F100\nM2'} />,
    );
    const code = within(container);

    expect(
      code
        .getByText((_, element) => element?.tagName === 'CODE' && element.textContent === 'G0 X0')
        .closest('li'),
    ).not.toHaveClass('program-source__line--active');
    expect(
      code
        .getByText(
          (_, element) => element?.tagName === 'CODE' && element.textContent === 'G1 X10 F100',
        )
        .closest('li'),
    ).toHaveClass('program-source__line--active');
    expect(code.getByText('M2').closest('li')).not.toHaveClass('program-source__line--active');
  });

  it('hebt G-Code-Wörter nur zur Anzeige hervor', () => {
    const { container } = render(
      <ProgramSource activeLine={null} source={'G1 X10 F100 (Kontur)'} />,
    );
    const code = within(container);

    expect(code.getByText('G1')).toHaveClass('gcode-token--command');
    expect(code.getByText('X10')).toHaveClass('gcode-token--word');
    expect(code.getByText('(Kontur)')).toHaveClass('gcode-token--comment');
  });
});
