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
      '.after-stop__state',
      '.wcs-select select',
    ]);
  });

  it('lässt „Stopp“ auf jeder Tafel in der Mitte, wie lang der Text auch ist', () => {
    // Sonst läge er auf der nächsten Tafel woanders, und unter dem Finger „Zurück zur Bedienung“.
    const rows = 'grid-template-rows: minmax(0, 1fr) var(--stop-height) minmax(0, 1fr);';
    expect(rule('.stop-panel')).toContain(rows);
    expect(rule('.stop-panel__text')).toMatch(/max-height:\s*100%;/);
    expect(rule('.stop-panel__text')).toMatch(/overflow:\s*auto;/);
    // Beobachter haben keinen Knopf. Was darunter steht, bleibt trotzdem dort.
    expect(rule('.stop-panel > .stop-panel__stop')).toMatch(/grid-row:\s*2;/);
    expect(rule('.stop-panel__footer')).toMatch(/grid-row:\s*3;/);
    expect(rule('.after-stop__close')).toMatch(/justify-self:\s*end;/);
    expect(rule('.after-stop__close')).toMatch(/align-self:\s*end;/);
  });

  it('macht die Tafel auf kleinen und quer gehaltenen Bildschirmen niedriger', () => {
    // Sonst passt der Satz zum Not-Aus nicht mehr über „Stopp“.
    const heightWithin = (media: string) =>
      css
        .split(`@media ${media} {`)
        .map((part) => /^[^@]*?--stop-height:\s*(\d+)px/.exec(part)?.[1]);
    expect(rule('.stop-panel')).toContain('--stop-height: 120px;');
    expect(heightWithin('(max-width: 480px), (max-height: 620px)')).toContain('100');
    expect(heightWithin('(max-height: 420px)')).toContain('80');
  });

  it('beginnt auf einem Stopp-Knopf kein Wischen', () => {
    expect(rule('.stop-button')).toMatch(/touch-action:\s*none/);
  });

  it('lässt niemanden mit zwei Fingern vergrößern oder durch Herunterziehen neu laden', () => {
    // „Stopp“ und die Tafel lagen dann außerhalb des Bildschirms.
    expect(rule('html')).toMatch(/touch-action:\s*pan-x pan-y;/);
    expect(rule('html')).toMatch(/overscroll-behavior:\s*none;/);
  });

  it('hält „Stopp“ im Hinweis in der Ecke, was auch darin steht', () => {
    // Zentriert rutschte er, sobald „Gelesen“ dazukam, und das lag dann unter dem Finger.
    expect(rule('.stop-notice')).toMatch(/grid-template-columns:\s*minmax\(0, 1fr\) auto;/);
    expect(rule('.stop-notice')).toMatch(/align-items:\s*start;/);
  });

  it('lässt sich rollen, was auf einem kleinen Bildschirm nicht passt', () => {
    expect(rule('.confirm-dialog')).toMatch(/max-height:\s*calc\(100vh - 32px\);/);
    expect(rule('.confirm-dialog')).toMatch(/overflow:\s*auto;/);
    expect(rule('.access-dialog')).toMatch(/overflow:\s*auto;/);
    expect(rule('.access-dialog')).toMatch(/place-content:\s*safe center;/);
    // Die Anmeldung beginnt unter dem Hinweis zum Stopp.
    expect(rule('.app-shell:has(.stop-notice) .access-dialog')).toMatch(/padding-top:\s*150px;/);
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
