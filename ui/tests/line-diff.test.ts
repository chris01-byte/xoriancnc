import { describe, expect, it } from 'vitest';

import { lineDiff } from '../src/features/profile/diff';

describe('Unterschied zweier Texte', () => {
  const text = 'eins\nzwei\ndrei\nvier';

  it.each<[string, string, string, string[]]>([
    ['keiner', text, text, []],
    // Alles danach ist nur verschoben. Früher stand dann jede Zeile zweimal da.
    ['eine neue Zeile', text, 'eins\nneu\nzwei\ndrei\nvier', ['+ neu']],
    ['eine, die fehlt', text, 'eins\ndrei\nvier', ['- zwei']],
    ['eine andere', text, 'eins\nZWEI\ndrei\nvier', ['- zwei', '+ ZWEI']],
    [
      'zwei an verschiedenen Stellen',
      text,
      'neu\neins\nzwei\ndrei\nVIER',
      ['+ neu', '- vier', '+ VIER'],
    ],
    ['vertauschte', 'eins\nzwei', 'zwei\neins', ['- eins', '+ eins']],
    ['gar nichts Gemeinsames', 'eins', 'zwei', ['- eins', '+ zwei']],
    ['alles neu', '', 'eins', ['- ', '+ eins']],
  ])('%s', (_, before, after, expected) => {
    expect(lineDiff(before, after)).toEqual(expected);
  });

  it('sucht in zwei sehr langen Texten nicht mehr nach dem Gemeinsamen, damit nichts hängt', () => {
    // Jede zweite Zeile ist gleich. Kürzere Texte zeigen sie nicht.
    const textOf = (word: string, count: number) =>
      Array.from({ length: count }, (_, line) => (line % 2 ? `gleich ${line}` : `${word} ${line}`));
    const compared = (lines: number) =>
      lineDiff(textOf('alt', lines).join('\n'), textOf('neu', lines).join('\n')).length;
    expect(compared(100)).toBe(100);
    expect(compared(2100)).toBeGreaterThan(4000);
  });
});
