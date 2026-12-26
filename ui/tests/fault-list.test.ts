import { describe, expect, it } from 'vitest';

import { damaged } from '../fault-check/damage';
import { faults } from '../fault-check/faults';

const sources = import.meta.glob<string>('../src/**/*.{css,ts,tsx}', {
  eager: true,
  import: 'default',
  query: '?raw',
});
const tests = Object.keys(import.meta.glob('./*.test.{ts,tsx}'));

/** Sonst fiele erst nach Minuten auf, dass ein Umbau einen Eintrag verwaist hat. */
describe('Fehlerliste', () => {
  it('nennt nur Stellen, die es genau einmal gibt', () => {
    const orphaned = faults.filter((fault) => {
      const text = sources[`../src/${fault.file}`];
      try {
        return text === undefined || damaged(text, fault) === text;
      } catch {
        return true;
      }
    });
    expect(orphaned.map(({ name }) => name)).toEqual([]);
  });

  it('nennt jeden Fehler einmal und nur Tests, die es gibt', () => {
    const names = faults.map(({ name }) => name);
    expect(names.filter((name, index) => names.indexOf(name) !== index)).toEqual([]);
    const missing = faults.flatMap(({ tests: names_ }) =>
      names_.filter((name) => !tests.some((file) => file.startsWith(`./${name}.test.`))),
    );
    expect(missing).toEqual([]);
  });

  it('baut keinen Fehler zweimal unter verschiedenen Namen ein', () => {
    const places = faults.map(({ after, before, file }) => JSON.stringify([file, before, after]));
    const twice = faults.filter((_, index) => places.indexOf(places[index]!) !== index);
    expect(twice.map(({ name }) => name)).toEqual([]);
  });
});
