import { afterEach, beforeEach, describe, expect, it } from 'vitest';

import { chooseTheme, currentTheme, restoreTheme, themeKey } from '../src/state/theme';
import { rule, sheet, sheetNames } from './styles';

const sources = import.meta.glob('../src/**/*.{ts,tsx}', {
  eager: true,
  import: 'default',
  query: '?raw',
}) as Record<string, string>;

function tokens(selector: string): Record<string, string> {
  const pairs = rule(selector, sheet('tokens.css').split('@media')[0]).matchAll(
    /--color-([\w-]+): ([^;]+);/g,
  );
  return Object.fromEntries([...pairs].map(([, name, value]) => [name!, value!]));
}

/** Leuchtdichte nach WCAG 2. */
function luminance(color: string): number {
  const [red, green, blue] = [1, 3, 5].map((from) => {
    const value = Number.parseInt(color.slice(from, from + 2), 16) / 255;
    return value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4;
  }) as [number, number, number];
  return 0.2126 * red + 0.7152 * green + 0.0722 * blue;
}

function contrast(one: string, other: string): number {
  const [dark, bright] = [luminance(one), luminance(other)].sort((a, b) => a - b) as [
    number,
    number,
  ];
  return (bright + 0.05) / (dark + 0.05);
}

const light = tokens(':root');
const themes = { hell: light, dunkel: { ...light, ...tokens(":root[data-theme='dark']") } };

/** Welche Schrift auf welchem Grund steht. Istwerte und was gerade fährt brauchen am meisten. */
const texts: readonly [text: string, ground: string, least: number][] = [
  ['text', 'field', 7],
  ['text', 'pane', 7],
  ['text-muted', 'field', 4.5],
  ['text-muted', 'pane', 4.5],
  ['title-text', 'title', 4.5],
  ['key-text', 'key', 7],
  ['key-chosen-text', 'key-chosen', 7],
  // Gesperrte Tasten sollen zurücktreten, aber lesbar bleiben.
  ['key-off-text', 'key-off', 3],
  ['state-text', 'danger', 4.5],
  ['state-text', 'danger-edge', 7],
  ['state-text', 'lost-stripe', 7],
  ['state-text', 'running', 4.5],
  ['state-text', 'action', 4.5],
  ['caution-text', 'caution', 7],
  ['idle-text', 'idle', 7],
  ['danger-soft-text', 'danger-soft', 4.5],
  ['caution-soft-text', 'caution-soft', 4.5],
  ['running-soft-text', 'running-soft', 4.5],
  ['action-soft-text', 'action-soft', 4.5],
  ['code-active-text', 'code-active', 4.5],
  ['code-command', 'field', 4.5],
  ['code-word', 'field', 7],
  ['code-comment', 'field', 4.5],
  // Linien, Balken und Rahmen.
  ['accent', 'key-chosen', 3],
  ['accent', 'pane', 3],
  ['preview-feed', 'preview', 3],
  ['preview-done', 'preview', 3],
  ['preview-active', 'preview', 3],
  ['legend-done', 'title', 3],
  ['legend-active', 'title', 3],
  ['legend-feed', 'title', 3],
];

describe.each(Object.entries(themes))('Farben %s', (name, colors) => {
  it.each(texts)('%s ist auf %s mit mindestens %d zu 1 zu lesen', (text, ground, least) => {
    if (name === 'dunkel' && text === 'accent' && ground === 'key-chosen') return; // Nur Zierde.
    expect(contrast(colors[text]!, colors[ground]!)).toBeGreaterThanOrEqual(least);
  });
});

describe('Gestaltung', () => {
  const styles = sheetNames.filter((name) => name !== 'tokens.css').map((name) => sheet(name));

  it('nennt Farben nur an einer Stelle', () => {
    for (const text of [...styles, ...Object.values(sources)]) {
      expect(text).not.toMatch(/#[0-9a-f]{3,8}\b(?!-)/i);
      expect(text).not.toMatch(/\b(rgba?|hsla?|oklch)\(/);
    }
  });

  it('hat keine Schatten, keine runden Ecken und keine Verläufe', () => {
    for (const css of styles) {
      expect(css).not.toMatch(/box-shadow|text-shadow/);
      expect([...css.matchAll(/border-radius:\s*([^;]+);/g)].map(([, value]) => value)).toEqual(
        css.includes('border-radius') ? expect.arrayContaining(['0']) : [],
      );
      expect(css).not.toMatch(/border-radius:\s*[1-9]/);
      // Streifen, Striche und eine Füllung haben harte Kanten. Zwei gleiche Farben sind kein Verlauf.
      for (const [, kind, stops] of css.matchAll(/(\w*-?linear-gradient)\(([^;]+)\)/g)) {
        const isFill = /^(var\(--color-accent\)), \1$/.test(stops!.trim().split('\n')[0]!);
        expect(kind === 'repeating-linear-gradient' || isFill || /^var/.test(stops!)).toBe(true);
      }
    }
  });
});

describe('Hell und dunkel', () => {
  beforeEach(() => localStorage.clear());
  afterEach(() => delete document.documentElement.dataset.theme);

  it('beginnt hell und merkt sich die Wahl auf diesem Gerät', () => {
    restoreTheme();
    expect(currentTheme()).toBe('light');
    chooseTheme('dark');
    expect(document.documentElement).toHaveAttribute('data-theme', 'dark');
    delete document.documentElement.dataset.theme;
    restoreTheme();
    expect(currentTheme()).toBe('dark');
    expect(localStorage.getItem(themeKey)).toBe('dark');
  });

  it('beginnt mit einem unbekannten Wert im Speicher hell', () => {
    localStorage.setItem(themeKey, 'sepia');
    restoreTheme();
    expect(currentTheme()).toBe('light');
  });
});
