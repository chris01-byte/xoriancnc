import { cleanup, fireEvent, render, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import { ProgramSource } from '../src/components/program-source';

afterEach(cleanup);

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

  it('SAFETY: zeichnet von einem großen Programm nur den sichtbaren Teil', () => {
    // 1 MiB hielt den Browser über eine Minute an, samt Stoppknopf (B-44).
    const source = Array.from({ length: 50_000 }, (_, index) => `G1 X${index + 1}`).join('\n');
    const { container } = render(<ProgramSource activeLine={40_001} source={source} />);
    const shown = () => Array.from(container.querySelectorAll('li'), (line) => line.textContent);
    expect(shown()[0]).toBe('G1 X1');
    expect(shown().length).toBeLessThan(200);

    const box = container.querySelector('.program-source__lines')!;
    fireEvent.scroll(box, { target: { scrollTop: 22 * 40_000 } });

    // Die Nummern zählt der Browser ab hier weiter.
    const start = Number(container.querySelector('ol')?.getAttribute('start'));
    expect(shown()[0]).toBe(`G1 X${start}`);
    expect(start).toBeLessThan(40_001);
    expect(container.querySelector('.program-source__line--active')).toHaveTextContent('G1 X40001');
    expect(shown().length).toBeLessThan(200);

    fireEvent.scroll(box, { target: { scrollTop: 22 * 60_000 } });
    expect(shown().at(-1)).toBe('G1 X50000');
  });

  it('SAFETY: zeichnet von überlangen Zeilen nur den Anfang', () => {
    // Eine Datei mit alten Mac-Zeilenenden ist eine einzige Zeile. Sie hielt die Seite 40 s an.
    const source = `G1 X1\r${'G1 X2 Y3\r'.repeat(100_000)}\nM2`;

    const { container } = render(<ProgramSource activeLine={null} source={source} />);

    const [first, last] = Array.from(container.querySelectorAll('li'), (line) => line.textContent);
    expect(first).toHaveLength(301);
    expect(first?.endsWith('…')).toBe(true);
    expect(last).toBe('M2');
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
