import { describe, expect, it } from 'vitest';

import { keepFromBrowser } from '../src/state/browser-keys';

/** Ob der Browser diese Taste bekommt. */
function reachesBrowser(key: string, modifiers: KeyboardEventInit = {}): boolean {
  const event = new KeyboardEvent('keydown', { key, cancelable: true, ...modifiers });
  keepFromBrowser(event);
  return !event.defaultPrevented;
}
const [ctrlKey, altKey, metaKey, shiftKey] = [true, true, true, true];

describe('SAFETY: Tasten des Browsers', () => {
  // Was er damit öffnet, schluckt den nächsten Druck, auch einen auf „Stopp“.
  it.each(['F1', 'F3', 'F5', 'F6', 'F7', 'F10', 'F12'])('%s bekommt er nie', (key) => {
    expect(reachesBrowser(key)).toBe(false);
    for (const modifier of [{ ctrlKey }, { altKey }, { metaKey }, { shiftKey }]) {
      expect(reachesBrowser(key, modifier)).toBe(false);
    }
  });

  it.each(['f', 'p', 'g', 'd', 's', 'o', 'h', 'j', 'l', 'u', 'F'])(
    'Strg+%s ebenso wenig, auch nicht mit der Befehlstaste',
    (key) => {
      expect(reachesBrowser(key, { ctrlKey })).toBe(false);
      expect(reachesBrowser(key, { metaKey })).toBe(false);
      expect(reachesBrowser(key)).toBe(true);
    },
  );

  it('Alt führt weder zurück noch in ein Menü', () => {
    for (const key of ['ArrowLeft', 'ArrowRight', 'Home', 'f', 'e', 'd', 'T', '1']) {
      expect(reachesBrowser(key, { altKey }), key).toBe(false);
      expect(reachesBrowser(key, { altKey, shiftKey }), key).toBe(false);
      expect(reachesBrowser(key), key).toBe(true);
    }
    // So schreibt ein Mac sein „@“ und seine eckigen Klammern.
    for (const key of ['@', '[', '|']) expect(reachesBrowser(key, { altKey }), key).toBe(true);
  });

  it('Umschalt macht aus Kopieren und Markieren nichts, was sich über die Seite legt', () => {
    // Entwicklerwerkzeuge, Suche in den Tabs, Browserdaten löschen, Taskmanager.
    for (const key of ['C', 'A', 'Delete', 'Backspace']) {
      expect(reachesBrowser(key, { ctrlKey, shiftKey }), key).toBe(false);
      expect(reachesBrowser(key, { ctrlKey }), key).toBe(true);
    }
    expect(reachesBrowser('Escape', { shiftKey })).toBe(false);
    for (const key of ['Z', 'V', 'ArrowLeft', 'End', '+']) {
      expect(reachesBrowser(key, { ctrlKey, shiftKey }), key).toBe(true);
    }
  });

  it('Schreiben, Vergrößern, Neuladen und der ganze Bildschirm bleiben ihm', () => {
    for (const key of [
      'a',
      'c',
      'v',
      'x',
      'z',
      'y',
      'ArrowLeft',
      'Backspace',
      '+',
      '-',
      '0',
      'r',
    ]) {
      expect(reachesBrowser(key, { ctrlKey }), key).toBe(true);
    }
    for (const key of ['F11', 'Escape', 'Enter', 'Tab', 'G', ' ']) {
      expect(reachesBrowser(key), key).toBe(true);
    }
    // Eckige Klammern stehen auf AltGr. Manche Browser melden das als Strg+Alt.
    expect(reachesBrowser('[', { ctrlKey, altKey })).toBe(true);
    expect(reachesBrowser('f', { altKey, modifierAltGraph: true })).toBe(true);
  });
});
