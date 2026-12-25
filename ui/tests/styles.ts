import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

const folder = resolve(import.meta.dirname, '../src/styles');

/** Der Text einer Stilvorlage, ohne Kommentare. */
export function sheet(name: string): string {
  return readFileSync(resolve(folder, name), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '');
}

/** Alle Vorlagen in der Reihenfolge, in der die Seite sie lädt. */
export const sheetNames = [...sheet('index.css').matchAll(/@import '\.\/([\w-]+\.css)';/g)].map(
  ([, name]) => name!,
);
export const allStyles = sheetNames.map(sheet).join('\n');

/** Was für genau diesen Selektor steht, in der Reihenfolge der Dateien. */
export function rule(selector: string, css = allStyles): string {
  const found = [...css.matchAll(/([^{}]+)\{([^{}]*)\}/g)].filter(
    ([, names]) => names?.trim().replace(/\s+/g, ' ') === selector,
  );
  if (found.length === 0) throw new Error(`Keine Regel für ${selector}.`);
  return found.map(([, , body]) => body!.replace(/\s+/g, ' ')).join('\n');
}
