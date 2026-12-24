/// <reference types="node" />
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

import { describe, expect, it } from 'vitest';

import { activities, programStates, type Activity } from '../src/api/protocol';
import { de } from '../src/i18n/de';
import {
  getProgramActionAvailability,
  getSetupActionAvailability,
  isAllowed,
  ruledActions,
} from '../src/state/action-availability';
import { baseStatus } from './fixtures';

const document = readFileSync(
  resolve(import.meta.dirname, '../../docs/service/zustandsmaschine.md'),
  'utf-8',
);

/** Liest die Tabelle unter einer Überschrift, ohne Kopf und Codezeichen. */
function table(heading: string): string[][] {
  const section = document.split(`${heading}\n`)[1]?.split('\n#')[0] ?? '';
  return section
    .split('\n')
    .filter((line) => line.startsWith('|'))
    .slice(2)
    .map((line) =>
      line
        .slice(1, -1)
        .split('|')
        .map((cell) => cell.replaceAll('`', '').trim()),
    );
}

const withoutMachine: readonly Activity[] = ['starting', 'failed'];
const withoutPower: readonly Activity[] = [...withoutMachine, 'estop', 'off'];

function allowedDuring(cell: string, activity: Activity): boolean {
  if (cell === 'immer') return !withoutMachine.includes(activity);
  if (cell === 'eingeschaltet') return !withoutPower.includes(activity);
  return cell.split(', ').includes(activity);
}

describe('Knöpfe und Regeln', () => {
  const matrix = new Map(
    table('## Was wann erlaubt ist').map(([action = '', ...cells]) => [action, cells]),
  );

  it.each(ruledActions)('%s ist genau dann bedienbar, wenn die Tabelle es erlaubt', (action) => {
    const [during = '', homed, program] = matrix.get(action) ?? [];
    expect(during).not.toBe('');
    for (const activity of activities) {
      for (const isHomed of [true, false]) {
        for (const state of programStates) {
          const status = {
            ...baseStatus,
            activity,
            homed: { x: true, y: true, z: isHomed },
            program: { ...baseStatus.program, state },
          };
          expect(isAllowed(status, action), `${action} ${activity} ${isHomed} ${state}`).toBe(
            allowedDuring(during, activity) &&
              (homed === 'nein' || isHomed) &&
              (program === 'nein' || state !== 'none'),
          );
        }
      }
    }
  });

  it('nennt jede Tätigkeit so wie die Tabelle', () => {
    const names = Object.fromEntries(
      table('## Was tut die Maschine?').map(([activity, name]) => [activity, name]),
    );

    expect(names).toEqual(de.activity);
  });

  it('lässt ohne bereite Steuerung nur das Anhalten zu', () => {
    const state = {
      connection: 'online' as const,
      status: { ...baseStatus, link: { ...baseStatus.link, linuxcnc: 'failed' as const } },
      lastSeq: 0,
      events: [],
      commandError: null,
    };
    const open = (availability: object) =>
      Object.entries(availability)
        .filter(([, value]) => value)
        .map(([name]) => name);

    // SAFETY: Der Service antwortet dann, dass das Kommando die Maschine nicht erreicht hat.
    expect(open(getSetupActionAvailability(state))).toEqual(['disable', 'jogStop']);
    expect(open(getProgramActionAvailability(state))).toEqual(['stop']);
    const offline = { ...state, connection: 'offline' as const, status: null };
    expect(open(getSetupActionAvailability(offline))).toEqual([]);
    expect(open(getProgramActionAvailability(offline))).toEqual([]);
  });
});
