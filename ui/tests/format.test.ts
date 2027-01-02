import { describe, expect, it } from 'vitest';

import {
  formatDuration,
  formatMillimetres,
  formatMoment,
  formatPosition,
  formatWaiting,
  isAmbiguous,
  parseNumber,
} from '../src/i18n/format';

describe('Zahlen und Zeiten', () => {
  it.each([
    [0, '0'],
    [-0.0001, '0'],
    [120.5, '120,5'],
    [-1234.5678, '-1234,568'],
  ])('schreibt %d mm als „%s“', (value, text) => {
    expect(formatMillimetres(value)).toBe(text);
  });

  it.each([
    [0, '0.000'],
    [-0.0004, '0.000'],
    [-0.0006, '-0.001'],
    [12.5, '12.500'],
    [-1234.5678, '-1234.568'],
  ])('schreibt die Position %d als „%s“', (value, text) => {
    // „-0.000“ sah aus, als stünde die Achse knapp daneben.
    expect(formatPosition(value)).toBe(text);
  });

  it.each([
    [0, 'etwa 5 s'],
    [42, 'etwa 40 s'],
    [97, 'etwa 95 s'],
    [100, 'etwa 2 min'],
    [3569, 'etwa 59 min'],
    [3571, 'etwa 1:00 h'],
    [7500, 'etwa 2:05 h'],
  ])('schätzt %d s als „%s“', (seconds, text) => {
    expect(formatDuration(seconds)).toBe(text);
  });

  it.each([
    ['24.000', true],
    ['1.600', true],
    ['-1.600', true],
    [' 240.000 ', true],
    // Davor steht eine Null, oder dahinter stehen nicht genau drei Ziffern.
    ['0.125', false],
    ['1.6', false],
    ['1.6000', false],
    ['2400.000', false],
    ['1,600', false],
    ['24000', false],
  ])('SAFETY: weiß, dass der Punkt in „%s“ auch die Tausender trennen kann (%s)', (text, is) => {
    expect(isAmbiguous(text)).toBe(is);
  });

  it('nennt das Datum nur, wenn es nicht heute war', () => {
    const now = new Date(2026, 6, 11, 23, 0);

    expect(formatMoment(new Date(2026, 6, 11, 14, 2).toISOString(), now)).toBe('14:02');
    expect(formatMoment(new Date(2026, 6, 10, 14, 2).toISOString(), now)).toBe('10.07., 14:02');
  });
});

it.each([
  [2, '2 Sekunden'],
  [119, '119 Sekunden'],
  [120, '2 Minuten'],
  [7199, '119 Minuten'],
  [7200, '2 Stunden'],
  [90_000, '25 Stunden'],
])('nennt nach %s Sekunden ohne Werte „%s“', (seconds, text) => {
  expect(formatWaiting(seconds)).toBe(text);
});

it.each([
  ['-3', -3],
  ['−3', -3],
  ['–0,5', -0.5],
  [' 8,25 ', 8.25],
  ['8.25', 8.25],
])('liest „%s“ als Zahl', (text, value) => {
  expect(parseNumber(text)).toBe(value);
});

it.each(['', ' ', '-', '−', '3−', 'acht', '3 mm', '1,2,3'])(
  'SAFETY: hält „%s“ für keine Zahl, auch nicht für 0',
  (text) => {
    expect(parseNumber(text)).toBeNaN();
  },
);
