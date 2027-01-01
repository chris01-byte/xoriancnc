/// <reference types="node" />
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

import { describe, expect, it } from 'vitest';

import {
  activities,
  programStates,
  type Activity,
  type StatusData,
  type StatusFields,
} from '../src/api/protocol';
import { de } from '../src/i18n/de';
import {
  getProgramActionAvailability,
  getSetupActionAvailability,
  isAllowed,
  ruledActions,
  unreadableFields,
} from '../src/state/action-availability';
import { missingBeforePower } from '../src/state/commissioning';
import { baseStatus, storeState, withProgram } from './fixtures';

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

    const shown = activities.map((activity) => [activity, de.machine[activity].title]);
    expect(names).toEqual(Object.fromEntries(shown));
  });

  it('bietet das Einschalten nur an, solange die Maschine nicht an ist', () => {
    const isOffered = (status: StatusData) =>
      getSetupActionAvailability(storeState({ status })).enable;
    expect(isOffered(baseStatus)).toBe(false);
    for (const power of ['off', 'estop'] as const) {
      expect(isOffered({ ...baseStatus, activity: power, machine_state: power })).toBe(true);
    }
    // Weiß es niemand, schadet ein Druck auch nicht.
    const unreadable: StatusData = { ...baseStatus };
    delete unreadable.machine_state;
    expect(isOffered(unreadable)).toBe(true);
  });

  it('SAFETY: bietet das Parken nur an, wenn im Profil steht, wo', () => {
    const offers = (parking: StatusData['parking']) =>
      getSetupActionAvailability(storeState({ status: { ...baseStatus, parking } })).park;
    expect(offers(baseStatus.parking)).toBe(true);
    expect(offers(null)).toBe(false);
    expect(offers(undefined)).toBe(false);
  });

  it('sagt, welche Seite vor dem Einschalten noch fehlt, aber nur, wo es darauf ankommt', () => {
    const { commissioning } = baseStatus;
    const pages = {
      ...commissioning.pages,
      card: 'done',
      estop: 'open',
      switches: 'open',
      drives: 'open',
    } as const;
    const see = (required: boolean) =>
      missingBeforePower({ ...baseStatus, commissioning: { ...commissioning, pages, required } });
    expect(see(true)).toEqual(['estop', 'switches']);
    expect(see(false)).toEqual([]);
    expect(missingBeforePower(null)).toEqual([]);
  });

  it('lässt ohne bereite Steuerung nur das Anhalten zu', () => {
    const state = storeState({
      status: { ...baseStatus, link: { ...baseStatus.link, linuxcnc: 'failed' } },
    });
    const open = (availability: object) =>
      Object.entries(availability)
        .filter(([, value]) => value)
        .map(([name]) => name);

    // SAFETY: Kommt das Anhalten nicht an, sagt es der Service oder die Oberfläche selbst.
    for (const useless of [
      state,
      storeState({ connection: 'interrupted' }),
      storeState({ connection: 'connecting', status: null }),
      storeState({ freshness: 'lost' }),
    ]) {
      expect(open(getSetupActionAvailability(useless))).toEqual(['disable', 'jogStop']);
      expect(open(getProgramActionAvailability(useless))).toEqual(['stop']);
    }
    expect(open(getSetupActionAvailability(storeState({ freshness: 'stale' })))).toContain('jog');
  });

  const loaded = withProgram();
  it.each<[keyof StatusFields, StatusFields | null]>([
    ['activity', null],
    ['link', null],
    ['homed', { ...loaded, homed: { x: false, y: false, z: false } }],
    ['program', baseStatus],
    ['position', loaded],
  ])('SAFETY: unlesbar erlaubt %s nicht mehr als sein schlechtester Wert', (name, worst) => {
    const allowed = (status: StatusData | null) =>
      ruledActions.filter((action) => isAllowed(status, action));
    const status: StatusData = { ...loaded };
    delete status[name as Exclude<keyof StatusFields, 'access'>];

    expect(allowed(status)).toEqual(allowed(worst));
    expect(unreadableFields(status)).toEqual([name]);
  });
});
