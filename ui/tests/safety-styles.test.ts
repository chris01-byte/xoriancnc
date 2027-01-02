import { describe, expect, it } from 'vitest';

import { allStyles, rule, sheet } from './styles';

const sources = import.meta.glob<string>('../src/**/*.tsx', {
  eager: true,
  import: 'default',
  query: '?raw',
});
const layer = (selector: string) => Number(/z-index: (\d+)/.exec(rule(selector))?.[1]);

describe('SAFETY: Quelltext', () => {
  it('benutzt nichts vom Browser, das den ersten Druck auf „Stopp“ schluckt', () => {
    // Eine aufgeklappte Liste schließt der erste Druck nur. Eine Rückfrage des Browsers hält alles an.
    for (const [file, text] of Object.entries(sources)) {
      expect(text, file).not.toMatch(/<select|<datalist|type="(date|time|color)"|showModal\(/);
      expect(text, file).not.toMatch(/\b(alert|confirm|prompt)\((?!\))/);
    }
    // „Passwort speichern?“ legt sich in einer Blase auf „Stopp“, und der erste Druck schließt sie.
    // Die Anmeldung fragt nur im Netz so, und dort gibt es kein „Stopp“ (access-dialog.test.tsx).
    const asking = Object.entries(sources).filter(([, text]) =>
      /type=("|\{[^}]*')password|autoComplete=(?!"off")/.test(text),
    );
    expect(asking.map(([file]) => file)).toEqual(['../src/components/access-dialog.tsx']);
  });
});

/**
 * Schutz, den nur die Stilvorlage gibt. Dass „Stopp“ immer ganz zu sehen ist, prüfen die Tests im
 * echten Browser.
 */
describe('SAFETY: Stilvorlage', () => {
  it('legt Tafel und Anmeldung über die Dialoge und den Hinweis zum Stopp über alles', () => {
    expect(layer('.lost, .login')).toBeGreaterThan(layer('.frame__layer'));
    expect(layer('.stop-notice')).toBeGreaterThan(layer('.lost, .login'));
    // Durchscheinende alte Werte wären noch zu lesen.
    expect(rule('.lost, .login')).toContain('background: var(--color-pane);');
  });

  it('beginnt alles, was die Seite verdeckt, unter der Kopfzeile', () => {
    const below = '.frame__body, .frame__layer, .lost, .login, .stop-notice';
    expect(rule(below)).toContain('grid-area: 2 / 1;');
    // Fest am Bildschirm hängt nur ein Hinweis, der nichts abfängt.
    const fixed = [...allStyles.matchAll(/([^{}]+)\{[^{}]*position:\s*fixed/g)];
    expect(fixed.map(([, selector]) => selector?.trim())).toEqual(['.press-hint']);
    expect(rule('.press-hint')).toContain('pointer-events: none;');
  });

  it('zeigt jedes Zeichen so, wie man es eingeben muss', () => {
    // Aus „--profile“ wurde auf dem Schirm ein langer Strich.
    expect(rule('body')).toContain('font-variant-ligatures: none;');
  });

  it('macht alle laufenden Werte blass, sobald sie nicht mehr aktuell sind', () => {
    const [, list, body] =
      /\[data-freshness='stale'\]\s*:is\(([\s\S]*?)\)\s*\{([^}]*)\}/.exec(allStyles) ?? [];
    expect(Number(/opacity:\s*([\d.]+)/.exec(body ?? '')?.[1])).toBeLessThanOrEqual(0.4);
    expect(list?.split(',').map((name) => name.trim())).toEqual([
      '.positions output',
      '.positions small',
      '.technology output',
      '.technology p',
      '.modes p',
      '.program-bar',
      '.signals dd',
      '.switches td',
      '.blocks',
      '.preview-canvas',
    ]);
  });

  it('beginnt auf einem Stopp-Knopf und einem Knopf zum Halten kein Wischen', () => {
    for (const selector of ['.stop-button', '.hold-button.touch-button', '.jog-key.touch-button']) {
      expect(rule(selector), selector).toContain('touch-action: none;');
    }
  });

  it('legt jede Taste des Kreuzes dorthin, wohin sie fährt', () => {
    // Zeile und Spalte. Oben ist plus, für Z wie für Y.
    const places = {
      'y-plus': '1 / 2',
      'x-minus': '2 / 1',
      'x-plus': '2 / 3',
      'y-minus': '3 / 2',
      'z-plus': '1 / 5',
      'z-minus': '3 / 5',
    };
    for (const [name, place] of Object.entries(places)) {
      expect(rule(`.jog-key[data-place='${name}']`), name).toContain(`grid-area: ${place};`);
    }
  });

  it('legt den Hinweis zum Stopp neben die Tasten, die jetzt helfen', () => {
    // „Maschine ausschalten“ und „Pause“ lagen darunter.
    expect(rule('.stop-notice')).toContain('margin-right: calc(var(--keys-width) + var(--gap));');
  });

  it('nimmt während des Schutzes nur im Dialog einen Druck zum Halten an', () => {
    const open = /body\[data-guarded\]\s+\.frame\s+:is\(([\s\S]*?)\)\s*\{([^}]*)\}/.exec(allStyles);
    expect(open?.[1]?.split(',').map((name) => name.trim())).toEqual([
      '.stop-button',
      '.stop-button *',
      '.dialog .hold-button',
      '.dialog .hold-button *',
    ]);
    expect(open?.[2]).toContain('pointer-events: auto;');
  });

  it('lässt einen Regler nur an seinem Griff fassen', () => {
    expect(rule('.slider input')).toContain('pointer-events: none;');
    // Senkrecht wischt der Browser. Er nimmt den Finger dem Griff dann weg.
    expect(rule('.slider__handle')).toContain('touch-action: pan-y;');
  });

  it('macht die PIN unleserlich, obwohl sie kein Passwortfeld ist', () => {
    expect(rule('.login__secret')).toContain('-webkit-text-security: disc;');
  });

  it('macht einen gedrückten Knopf zum Anhalten nie grau', () => {
    // Grau heißt „gesperrt“. Wer „Stopp“ hielt, glaubte, es ginge nicht.
    const pressed = '.touch-button--danger:active:not(:disabled)';
    expect(rule(pressed)).toContain('background-color: var(--color-danger-edge);');
  });

  it('lässt niemanden mit zwei Fingern vergrößern oder durch Herunterziehen neu laden', () => {
    // „Stopp“ läge dann außerhalb des Bildschirms.
    expect(rule('html')).toContain('touch-action: pan-x pan-y;');
    expect(rule('html')).toContain('overscroll-behavior: none;');
    expect(rule('body')).toContain('overflow: hidden;');
  });

  it('hält die Knöpfe eines Dialogs im Bild und sagt, dass darüber noch etwas steht', () => {
    // Auf kleinen Bildschirmen war „Programm starten“ frei, und die halbe Prüfung nicht zu sehen.
    expect(rule('.dialog__actions')).toContain('position: sticky; bottom: 0;');
    expect(rule('.dialog__body')).toContain('container-type: scroll-state;');
    expect(sheet('dialogs.css').replace(/\s+/g, ' ')).toContain(
      '@container scroll-state(scrollable: bottom) { .dialog__actions::before, .dialog__actions::after { opacity: 1; } }',
    );
  });

  it('SAFETY: lässt nichts aus dem unteren Dialog durch den oberen scheinen', () => {
    // In der Rückfrage vor „Zurücknehmen“ stand eine Taste der Liste darunter mitten im Satz.
    expect(rule('.dialog-layer')).toContain('isolation: isolate;');
  });

  it('legt den Knopf in jedem Werkzeugwechsel an dieselbe Stelle', () => {
    // Der nächste Wechsel kann sofort folgen, und wird der Satz zur Spindel kürzer, rutschte der Knopf
    // sonst unter dem Finger weg.
    expect(rule('.dialog.tool-change')).toMatch(/height: min\(\d+px, 100%\);/);
    expect(rule('.tool-change__confirm')).toContain('position: sticky; bottom: 0;');
    expect(rule('.tool-change__confirm')).toContain('align-self: end;');
    expect(rule('.tool-change__confirm')).toContain('grid-template-rows: auto 96px auto;');
  });
});
