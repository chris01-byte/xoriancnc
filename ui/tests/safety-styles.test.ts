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
    expect(rule('.connection-lost')).toMatch(/position:\s*fixed/);
    expect(rule('.connection-lost')).toMatch(/inset:\s*0;/);
    // Durchscheinende alte Werte wären noch zu lesen.
    expect(rule('.connection-lost')).toMatch(/background:\s*var\(--color-bg\);/);
    expect(layer('.connection-lost')).toBeGreaterThan(layer('.dialog-backdrop'));
    expect(layer('.stop-notice')).toBeGreaterThan(layer('.connection-lost'));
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
      '.wcs-select select',
    ]);
  });

  it('nimmt nach dem Verschwinden einer Tafel nur noch Stopp an', () => {
    expect(rule('body[data-guarded] .app-shell')).toMatch(/pointer-events:\s*none/);
    expect(rule('body[data-guarded] .stop-button')).toMatch(/pointer-events:\s*auto/);
    // Eine andere Regel mit „auto“ machte ihren Knopf darunter wieder klickbar.
    expect(css.match(/pointer-events:\s*auto/g)).toHaveLength(1);
  });

  it('beginnt auf einem Stopp-Knopf kein Wischen', () => {
    expect(rule('.stop-button')).toMatch(/touch-action:\s*none/);
  });
});
