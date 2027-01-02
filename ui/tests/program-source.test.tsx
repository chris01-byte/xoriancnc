import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { BlockDisplay } from '../src/components/block-display';
import { ProgramEditor } from '../src/components/program-editor';
import { lineHeightPx, ProgramSource } from '../src/components/program-source';
import {
  countLines,
  isEditable,
  mostEditableCharacters,
  mostEditableLines,
} from '../src/features/program/editable';
import { de } from '../src/i18n/de';
import { sheet } from './styles';

afterEach(cleanup);
const shown = () => Array.from(document.querySelectorAll('li'), (line) => line.textContent);
const active = () => document.querySelector('[aria-current]')?.textContent;

describe('ProgramSource', () => {
  it('nummeriert die Zeilen und markiert ausschließlich die aktuelle', () => {
    render(<ProgramSource activeLine={2} source={'G0 X0\nG1 X10 F100\r\nM2'} />);
    expect(shown()).toEqual(['1G0 X0', '2G1 X10 F100', '3M2']);
    expect(active()).toBe('2G1 X10 F100');
    expect(document.querySelectorAll('[aria-current]')).toHaveLength(1);
  });

  it('SAFETY: zeichnet von einem großen Programm nur den sichtbaren Teil', () => {
    // 1 MiB hielt den Browser über eine Minute an, samt Stoppknopf (B-44).
    const source = Array.from({ length: 50_000 }, (_, index) => `G1 X${index + 1}`).join('\n');
    render(<ProgramSource activeLine={40_001} source={source} />);
    expect(shown()[0]).toBe('1G1 X1');
    expect(shown().length).toBeLessThan(200);

    const box = document.querySelector('.code-listing')!;
    fireEvent.scroll(box, { target: { scrollTop: lineHeightPx * 40_000 } });
    expect(active()).toBe('40001G1 X40001');
    expect(shown().length).toBeLessThan(200);
    // Was fehlt, ist als Platz da, sonst stünde alles an der falschen Stelle.
    const { paddingBottom, paddingTop } = document.querySelector('ol')!.style;
    const drawn = shown().length * lineHeightPx;
    expect(Number.parseInt(paddingTop) + drawn + Number.parseInt(paddingBottom)).toBe(
      50_000 * lineHeightPx,
    );

    fireEvent.scroll(box, { target: { scrollTop: lineHeightPx * 60_000 } });
    expect(shown().at(-1)).toBe('50000G1 X50000');
  });

  it('SAFETY: zeichnet von überlangen Zeilen nur den Anfang', () => {
    // Eine Datei mit alten Mac-Zeilenenden ist eine einzige Zeile. Sie hielt die Seite 40 s an.
    const source = `G1 X1\r${'G1 X2 Y3\r'.repeat(100_000)}\nM2`;
    render(<ProgramSource activeLine={null} source={source} />);
    const [first, last] = shown();
    expect(first).toHaveLength(1 + 301);
    expect(first?.endsWith('…')).toBe(true);
    expect(last).toBe('2M2');
  });

  it('hebt G-Code-Wörter nur zur Anzeige hervor', () => {
    render(<ProgramSource activeLine={null} source={'G1 X10 F100 (Kontur)'} />);
    expect(screen.getByText('G1')).toHaveClass('gcode__command');
    expect(screen.getByText('X10')).toHaveClass('gcode__word');
    expect(screen.getByText('(Kontur)')).toHaveClass('gcode__comment');
  });

  it('rechnet mit derselben Zeilenhöhe wie die Stilvorlage', () => {
    // Sonst stünde beim Rollen das Falsche im Bild.
    expect(sheet('tokens.css')).toContain(`--code-line: ${lineHeightPx}px;`);
  });
});

describe('BlockDisplay', () => {
  const source = Array.from({ length: 500 }, (_, index) => `G1 X${index + 1}`).join('\n');

  it('stellt den aktiven Satz genau in die Mitte, auch am Anfang und am Ende', () => {
    for (const line of [1, 250, 500]) {
      render(<BlockDisplay activeLine={line} source={source} />);
      const lines = shown();
      expect(lines.length % 2).toBe(1);
      expect(lines[(lines.length - 1) / 2]).toBe(`${line}G1 X${line}`);
      expect(active()).toBe(`${line}G1 X${line}`);
      cleanup();
    }
  });
});

describe('ProgramEditor', () => {
  const field = () => screen.getByRole<HTMLTextAreaElement>('textbox', { name: de.program.code });
  const editor = (text: string, props: object = {}) => (
    <ProgramEditor
      faultyLine={null}
      label={de.program.code}
      onChange={vi.fn()}
      showsSearch={false}
      text={text}
      {...props}
    />
  );

  it('SAFETY: zeichnet auch von den Nummern nur die sichtbaren', () => {
    render(editor('G1 X1\n'.repeat(15_000)));
    expect(shown().length).toBeLessThan(200);
    expect(shown()[0]).toBe('1');
    fireEvent.scroll(field(), { target: { scrollTop: lineHeightPx * 10_000 } });
    expect(shown()).toContain('10001');
    expect(shown().length).toBeLessThan(200);
    // Sie rollen mit.
    expect(document.querySelector('.editor__numbers')!.scrollTop).toBe(lineHeightPx * 10_000);
  });

  it('zählt so viele Zeilen, wie der Text hat', () => {
    const { rerender } = render(editor(''));
    expect(shown()).toEqual(['1']);
    rerender(editor('a\nb\n'));
    expect(shown()).toEqual(['1', '2', '3']);
  });

  it.each([
    ['einem großen Feld stehen vier Zeilen darüber', 20, 195],
    ['einem flachen ist die Zeile selbst noch zu sehen', 3, 198],
  ])('springt zur Zeile mit dem Fehler, und in %s', (_, linesInSight, first) => {
    const { rerender } = render(editor('G1\n'.repeat(300)));
    const clientHeight = { value: lineHeightPx * linesInSight + 5 };
    Object.defineProperty(field(), 'clientHeight', clientHeight);
    rerender(editor('G1\n'.repeat(300), { faultyLine: 200 }));
    expect(field().scrollTop).toBe(lineHeightPx * first);
    fireEvent.scroll(field());
    expect(document.querySelector('[data-faulty]')).toHaveTextContent('200');
  });

  it('sucht weiter, beginnt am Ende wieder vorn und ersetzt alle', () => {
    const onChange = vi.fn();
    render(editor('G1 X1\nG1 X2\nG0 X1', { onChange, showsSearch: true }));
    const next = screen.getByRole('button', { name: de.program.findNext });
    const replaceAll = screen.getByRole('button', { name: de.program.replaceAll });
    expect(next).toBeDisabled();
    expect(replaceAll).toBeDisabled();
    fireEvent.change(screen.getByLabelText(de.program.search), { target: { value: 'X1' } });
    const selected = () => field().value.slice(field().selectionStart, field().selectionEnd);
    field().setSelectionRange(0, 0);
    for (const start of [3, 15, 3]) {
      fireEvent.click(next);
      expect(selected()).toBe('X1');
      expect(field().selectionStart).toBe(start);
    }
    fireEvent.change(screen.getByLabelText(de.program.replace), { target: { value: 'X9' } });
    fireEvent.click(replaceAll);
    expect(onChange).toHaveBeenLastCalledWith('G1 X9\nG1 X2\nG0 X9');
  });

  it('ist beim Öffnen zu sehen und bringt auch ins Bild, was sie findet', () => {
    // Auf einem Telefon ging sie weit über der Taste auf, und die gefundene Zeile lag darunter.
    const seen = vi.spyOn(Element.prototype, 'scrollIntoView');
    render(editor('G1 X1\nG1 X2', { showsSearch: true }));
    const search = screen.getByLabelText(de.program.search);
    expect(search).toHaveFocus();
    fireEvent.change(search, { target: { value: 'X2' } });
    expect(seen).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: de.program.findNext }));
    expect(seen.mock.contexts).toEqual([field()]);
  });
});

describe('Größengrenze', () => {
  it('SAFETY: lässt nichts bearbeiten, bei dem jede Taste die Seite anhielte', () => {
    expect(isEditable('G1\n'.repeat(mostEditableLines - 1))).toBe(true);
    expect(isEditable('G1\n'.repeat(mostEditableLines))).toBe(false);
    expect(isEditable('x'.repeat(mostEditableCharacters))).toBe(true);
    expect(isEditable('x'.repeat(mostEditableCharacters + 1))).toBe(false);
  });

  it('zählt Zeilen wie der Texteditor', () => {
    expect(['', 'a', 'a\n', 'a\r\nb', '\n\n'].map(countLines)).toEqual([1, 1, 2, 2, 3]);
  });
});
