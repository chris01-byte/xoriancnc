import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

import { describe, expect, it } from 'vitest';

const css = readFileSync(resolve(import.meta.dirname, '../src/styles/global.css'), 'utf8').replace(
  /\/\*[\s\S]*?\*\//g,
  '',
);

/** Nur was für diese Bildschirme gilt. */
function only(media: string): string {
  return css
    .split('@media ')
    .filter((part) => part.startsWith(`${media} {`))
    .map((part) => part.slice(media.length + 2, part.indexOf('\n}')))
    .join('\n');
}
const small = only('(max-width: 480px), (max-height: 620px)');
const low = only('(max-height: 420px)');

/** Was für diesen Selektor steht, in der Reihenfolge der Datei. */
function rule(selector: string, sheet = css): string {
  const found = [...sheet.matchAll(/([^{}]+)\{([^{}]*)\}/g)].filter(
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

  it('macht „Stopp“ auf kleinen und quer gehaltenen Bildschirmen niedriger', () => {
    // Sonst passt der Satz zum Not-Aus nicht mehr darüber.
    expect(rule('.app-shell')).toContain('--stop-height: 120px;');
    expect(rule('.app-shell', small)).toContain('--stop-height: 100px;');
    expect(rule('.app-shell', low)).toContain('--stop-height: 80px;');
    expect(rule('.stop-panel', small)).toMatch(/gap:\s*8px;\s*padding:\s*16px;/);
    expect(rule('.stop-panel h1', small)).toMatch(/font-size:\s*1\.4rem;/);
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
    expect(rule('.stop-notice > .stop-notice__stop')).toMatch(/grid-column:\s*2;/);
    expect(rule('.stop-notice > .stop-notice__stop')).toMatch(/align-self:\s*start;/);
  });

  it('lässt den Hinweis über dem „Stopp“ einer Tafel enden', () => {
    // Am Telefon verdeckte er ihn, und „Gelesen“ lag darauf.
    expect(rule('.stop-notice')).toContain('max-height: calc(50% - var(--stop-height) / 2);');
    // Der Text gibt nach und lässt sich rollen. „Gelesen“ bleibt zu sehen, quer gehalten daneben.
    expect(rule('.stop-notice')).toMatch(/grid-template-rows:\s*minmax\(0, 1fr\) auto;/);
    expect(rule('.stop-notice > .stop-notice__dismiss')).toMatch(/grid-row:\s*2;/);
    expect(rule('.stop-notice__text')).toMatch(/overflow:\s*auto;/);
    expect(rule('.stop-notice', low)).toContain('grid-template-rows: minmax(0, 1fr);');
    expect(rule('.stop-notice', low)).toContain('grid-template-columns: auto minmax(0, 1fr) auto;');
    expect(rule('.stop-notice > .stop-notice__dismiss', low)).toContain('grid-area: 1 / 1;');
    expect(rule('.stop-notice__text', low)).toContain('grid-column: 2;');
    expect(rule('.stop-notice > .stop-notice__stop', low)).toContain('grid-area: 1 / 3;');
  });

  it('lässt keine Ansicht breiter werden als den Bildschirm', () => {
    // Sonst vergrößert ein Telefon die ganze Seite, und die Tafel liegt zum Teil daneben.
    const views = rule('.execute-view, .program-view, .tools-view, .diagnostics-view');
    expect(views).toContain('grid-template-columns: minmax(0, 1fr);');
    expect(rule('.section-heading')).toMatch(/flex-wrap:\s*wrap;/);
    expect(rule('.key-jog')).toMatch(/flex-wrap:\s*wrap;/);
  });

  it('lässt sich rollen, was auf einem kleinen Bildschirm nicht passt', () => {
    expect(rule('.confirm-dialog')).toMatch(/max-height:\s*calc\(100vh - 32px\);/);
    expect(rule('.confirm-dialog')).toMatch(/overflow:\s*auto;/);
    expect(rule('.access-dialog')).toMatch(/overflow:\s*auto;/);
    expect(rule('.access-dialog')).toMatch(/place-content:\s*safe center;/);
    // Die Anmeldung beginnt unter dem Hinweis zum Stopp.
    expect(rule('.app-shell:has(.stop-notice) .access-dialog')).toMatch(/padding-top:\s*150px;/);
  });

  it('sagt im Startdialog, dass unter den Knöpfen noch etwas steht', () => {
    // Auf kleinen Bildschirmen war „Programm starten“ frei, und die halbe Prüfung nicht zu sehen.
    expect(rule('.start-dialog')).toMatch(/container-type:\s*scroll-state;/);
    expect(css).toMatch(
      /@container scroll-state\(scrollable: bottom\) \{\s*\.start-dialog__actions::before \{\s*opacity: 1;/,
    );
  });

  it('lässt „Stopp“ über allem stehen, was darunter schon offen war, aber unter einer neuen Tafel', () => {
    // Unter dem Werkzeugwechsel lag eine Rückfrage. Der Druck traf dann sie.
    const height = (selector: string) => Number(/z-index:\s*(\d+);/.exec(rule(selector)!)![1]);
    expect(rule('.remaining-stop')).toMatch(/position:\s*fixed;/);
    expect(height('.remaining-stop')).toBeGreaterThan(height('.dialog-backdrop'));
    expect(height('.remaining-stop')).toBeLessThan(height('.stop-panel'));
  });

  it('legt die Knöpfe in jedem Werkzeugwechsel an dieselbe Stelle', () => {
    // Sonst liegt im nächsten „Programm stoppen“, wo eben noch der Knopf zum Bestätigen war. Und
    // wird der Satz zur Spindel kürzer, rutschten sie unter dem Finger weg.
    expect(rule('.tool-change-dialog')).toMatch(/align-self:\s*end;/);
    expect(rule('.tool-change-dialog')).toMatch(/margin-bottom:\s*var\(--below\);/);
  });

  it('zeigt die Folge des Bestätigens und jeden Ablehnungsgrund immer mit den Knöpfen', () => {
    const consequence =
      '.tool-change-dialog .confirm-dialog__actions > .tool-change-dialog__consequence';
    expect(rule(consequence)).toMatch(/flex-basis:\s*100%;/);
    expect(rule('.tool-change-dialog__confirmed')).toMatch(/border:.*var\(--color-warning\);/);
  });

  it('hält im Werkzeugwechsel beide Knöpfe im Bild und die Hand auf dem Knopf', () => {
    // Auf niedrigen Bildschirmen läge „Programm stoppen“ sonst unter dem Rand.
    const actions = rule('.tool-change-dialog .confirm-dialog__actions');
    expect(actions).toMatch(/position:\s*sticky;\s*bottom:\s*0;/);
    // Sonst schiene der Text darunter durch.
    expect(actions).toMatch(/background:\s*var\(--palette-1d2933\);/);
    const buttons = '.tool-change-dialog .confirm-dialog__actions > *';
    expect(rule(buttons)).toMatch(/min-height:\s*72px;/);
    expect(rule(buttons, small)).toMatch(/min-height:\s*60px;/);
    // Gesperrt sieht er aus wie jeder gesperrte Knopf, und die Füllung liegt unter der Schrift.
    expect(rule('.touch-button:disabled')).toMatch(/cursor:\s*not-allowed;/);
    expect(rule('.hold-button')).not.toMatch(/(^|\s)(color|background):/);
    expect(rule('.hold-button__fill')).toMatch(/z-index:\s*-1;/);
    expect(rule('.hold-button')).toMatch(/isolation:\s*isolate;/);
    // Sonst nähme der Browser den Finger mitten im Halten zum Rollen.
    expect(rule('.hold-button')).toMatch(/touch-action:\s*none;/);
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
