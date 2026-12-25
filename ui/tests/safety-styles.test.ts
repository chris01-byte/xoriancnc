import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

import { describe, expect, it } from 'vitest';

const css = readFileSync(resolve(import.meta.dirname, '../src/styles/global.css'), 'utf8').replace(
  /\/\*[\s\S]*?\*\//g,
  '',
);

/** Was für diesen Selektor steht, in der Reihenfolge der Datei. */
function rule(selector: string): string {
  const found = [...css.matchAll(/([^{}]+)\{([^{}]*)\}/g)].filter(
    ([, names]) => names?.trim().replace(/\s+/g, ' ') === selector,
  );
  expect(found, selector).not.toHaveLength(0);
  return found.map(([, , body]) => body).join('\n');
}

function layer(selector: string): number {
  return Number(/z-index:\s*(\d+)/.exec(rule(selector))?.[1]);
}

/** Schutz, den nur die Stilvorlage gibt. Kein anderer Test sähe, wenn er fehlt. */
describe('SAFETY: Stilvorlage', () => {
  it('legt die Tafel über alles und nur den Hinweis zum Stopp darüber', () => {
    expect(rule('.stop-panel')).toMatch(/position:\s*fixed/);
    expect(rule('.stop-panel')).toMatch(/inset:\s*0;/);
    // Durchscheinende alte Werte wären noch zu lesen.
    expect(rule('.stop-panel')).toMatch(/background:\s*var\(--color-bg\);/);
    expect(layer('.stop-panel')).toBeGreaterThan(layer('.dialog-backdrop'));
    expect(layer('.stop-notice')).toBeGreaterThan(layer('.stop-panel'));
    expect(layer('.stop-notice')).toBeGreaterThan(layer('.access-dialog'));
  });

  it('macht alle laufenden Werte grau, sobald sie nicht mehr aktuell sind', () => {
    const [, list, body] =
      /\[data-freshness='stale'\]\s*:is\(([\s\S]*?)\)\s*\{([^}]*)\}/.exec(css) ?? [];
    expect(body).toMatch(/color:/);
    expect(body).toMatch(/filter:\s*grayscale\(1\)/);
    expect(list?.split(',').map((name) => name.trim())).toEqual([
      '.status-fact dd',
      '.program-facts dd',
      '.diagnostics-telemetry dd',
      '.diagnostics-links dd',
      '.dro-value output',
      '.override-slider output',
      '.mdi-panel__modes',
      '.signal-light',
      '.single-block-control',
      '.tools-view__active',
      '.tools-table__active',
      '.program-source__line--active',
      '.wcs-select select',
    ]);
  });

  it('lässt „Stopp“ auf jeder Tafel an derselben Stelle', () => {
    // Zurück geht es nur in der Ecke. Wer langsam weiterdrückt, traf es sonst.
    const rows =
      /grid-template-rows:\s*minmax\(min-content, 1fr\) auto minmax\(min-content, 1fr\);/;
    expect(rule('.stop-panel')).toMatch(rows);
    expect(rule('.after-stop__close')).toMatch(/justify-self:\s*end;/);
    expect(rule('.after-stop__close')).toMatch(/align-self:\s*end;/);
  });

  it('beginnt auf einem Stopp-Knopf kein Wischen', () => {
    expect(rule('.stop-button')).toMatch(/touch-action:\s*none/);
  });

  it('lässt niemanden mit zwei Fingern vergrößern', () => {
    // „Stopp“ und die Tafel lagen dann außerhalb des Bildschirms.
    expect(rule('html')).toMatch(/touch-action:\s*pan-x pan-y;/);
  });

  it('hebt bei der Anmeldung nach einer Unterbrechung die Warnung hervor', () => {
    const warning = rule('.access-dialog > .access-dialog__warning');
    expect(warning).toMatch(/border-left:\s*6px solid var\(--color-danger\)/);
    expect(warning).toMatch(/background:/);
  });

  it('gibt den langen Angaben der Kopfzeile genug Platz', () => {
    for (const columns of [2, 3]) {
      const wide = `grid-column: span ${columns};`;
      expect(rule(`.status-fact--columns-${columns}`)).toContain(wide);
    }
  });
});
