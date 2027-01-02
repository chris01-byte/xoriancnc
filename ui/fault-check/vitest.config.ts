import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

import { defineConfig, mergeConfig } from 'vitest/config';

import base from '../vite.config.ts';
import { damaged, type Damage } from './damage.ts';

/**
 * Dieselben Tests wie sonst, nur mit dem einen Fehler, den `run.ts` in der Umgebung nennt. Er steht
 * nur im Speicher dieses Laufs, die Dateien bleiben, wie sie sind.
 */
const damage: Damage | null = JSON.parse(process.env.XORIAN_FAULT ?? 'null');
const root = resolve(import.meta.dirname, '..');

export default mergeConfig(
  base,
  defineConfig({
    root,
    plugins: [
      {
        name: 'built-in-fault',
        enforce: 'pre',
        load(id) {
          const [path, query] = id.split('?');
          if (damage === null || path !== resolve(root, 'src', damage.file)) return null;
          const text = damaged(readFileSync(path, 'utf8'), damage);
          return query === 'raw' ? `export default ${JSON.stringify(text)}` : text;
        },
      },
    ],
    test: {
      // Er liest die Quellen und fände jeden eingebauten Fehler, ohne dass ein Test etwas bemerkt.
      exclude: ['tests/fault-list.test.ts'],
      // Jeder Lauf bekommt einen Kern, `run.ts` startet so viele Läufe, wie es Kerne gibt. Nur der
      // Gegenlauf ohne Fehler ist allein und nimmt alle.
      fileParallelism: damage === null,
    },
  }),
);
