import { act, waitFor } from '@testing-library/react';
import { expect, vi } from 'vitest';

import type {
  ControllerDetection,
  ProfileActivation,
  ProfileApi,
  ProfileChange,
  ProfileDescriptor,
  ProfileEdit,
  ProfileValidation,
  ProfileValidationError,
  ProfileValue,
  ProfileValues,
  ProfileWarning,
} from '../src/api/profile-api';
import type { StoredText } from '../src/api/stored-text';
import { refusedProfile, Shelf, stored } from './stored';

export const profileToml = `[machine]
name = "Simulator"
type = "mill"
units = "mm"

[controller]
type = "sim"
`;

/** Ein Profil der Liste. Ohne Angabe ist es ein Entwurf. */
export const descriptor = (
  name: string,
  changes: Partial<ProfileDescriptor> = {},
): ProfileDescriptor => ({
  name,
  active: false,
  draft: changes.active !== true,
  changed_by_hand: false,
  file_missing: false,
  version: null,
  ...changes,
});

/** Das Profil, mit dem die Maschine läuft. */
export const active = (name = 'sim', changes: Partial<ProfileDescriptor> = {}) =>
  descriptor(name, { active: true, draft: false, ...changes });

/** Eines, das früher galt. */
export const former = (name: string) => descriptor(name, { draft: false });

export type FakeProfiles = ReturnType<typeof fakeProfiles>;

/** Ein Service, der Profile so einfach liest und ablegt, wie es die Tests brauchen. */
export function fakeProfiles(initial: ProfileDescriptor[] = [active()]) {
  let profiles = [...initial];
  const shelf = new Shelf(
    initial.map(({ name }) => [name, profileToml]),
    refusedProfile,
  );
  return {
    list: vi
      .fn<ProfileApi['list']>()
      .mockImplementation(async () =>
        profiles.map((profile) => ({ ...profile, version: shelf.version(profile.name) })),
      ),
    read: vi
      .fn<ProfileApi['read']>()
      .mockImplementation(async (name) => stored(shelf.text(name) ?? profileToml)),
    readActivated: vi.fn<ProfileApi['readActivated']>().mockResolvedValue(profileToml),
    save: vi.fn<ProfileApi['save']>().mockImplementation(async (name, content, seen) => {
      const saved = descriptor(name, { version: shelf.save(name, content, seen) });
      profiles = [...profiles.filter((profile) => profile.name !== name), saved];
      return saved;
    }),
    remove: vi.fn<ProfileApi['remove']>().mockImplementation(async (name, seen) => {
      shelf.remove(name, seen);
      profiles = profiles.filter((profile) => profile.name !== name);
    }),
    edit: vi
      .fn<ProfileApi['edit']>()
      .mockImplementation(async (content, changes) => edited(content, changes)),
    validate: vi.fn<ProfileApi['validate']>().mockImplementation(async (name) => valid(name)),
    activate: vi.fn<ProfileApi['activate']>().mockImplementation(async (name, content) => {
      if (shelf.text(name) !== content) {
        const message = `„${name}“ lautet inzwischen anders.`;
        return { name, status: 'rejected', reason: 'confirmation_required', message };
      }
      profiles = profiles.map((profile) => ({
        ...profile,
        active: profile.name === name,
        draft: profile.name === name ? false : profile.draft,
      }));
      return accepted(name);
    }),
    detect: vi.fn<ProfileApi['detect']>().mockImplementation(async (name) => detected(name)),
    shelf,
  } satisfies ProfileApi & { shelf: Shelf };
}

/** Der Service gibt jeden Text erst her, wenn der Test es sagt. */
export function answersOnDemand(api: FakeProfiles) {
  const waiting = new Map<string, (answer: StoredText) => void>();
  const given = new Map<string, string>();
  api.read.mockImplementation((name) => {
    const text = given.get(name);
    if (text !== undefined) return Promise.resolve(stored(text));
    return new Promise((resolve) => waiting.set(name, resolve));
  });
  return {
    give: async (name: string, text: string) => {
      await waitFor(() => expect(waiting.has(name)).toBe(true));
      given.set(name, text);
      api.shelf.becomes(name, text);
      await act(async () => waiting.get(name)?.(stored(text)));
    },
  };
}

export const valid = (name: string): ProfileValidation => ({
  name,
  valid: true,
  errors: [],
  warnings: [],
  machine: null,
});

export const warning = (code: string, changes: Partial<ProfileWarning> = {}): ProfileWarning => ({
  id: `${code}:axes.x`,
  path: 'axes.x',
  message: `Folge von ${code}`,
  confirmed: false,
  ...changes,
});

export const accepted = (name: string): ProfileActivation => ({ name, status: 'accepted' });

export const detected = (name: string): ControllerDetection => ({
  name,
  controller: {
    type: 'sim',
    board: null,
    card: null,
    matches: null,
    message: 'Der Simulator braucht keine Karte.',
  },
});

/** Ohne das gilt kein Profil. Der echte Service verlangt viel mehr. */
const needed = ['machine.name', 'controller.type', 'axes.x.max_mm'];

/** Was der Service antwortet, wenn er einen Text gelesen und geändert hat. */
export function edited(content: string | null, changes: readonly ProfileChange[]): ProfileEdit {
  const text = withChanges(content ?? '# Neues Profil\n', changes);
  const values = valuesOf(text);
  return { content: text, values, unreadable: null, errors: missingIn(values, needed) };
}

/** Nennt jede dieser Stellen, an der nichts steht. */
export function missingIn(
  values: ProfileValues,
  paths: readonly string[],
): ProfileValidationError[] {
  return paths
    .filter((path) => valueAt(values, path) === undefined)
    .map((path) => ({
      path,
      expected: 'einen Wert',
      found: 'nichts',
      message: 'Diese Angabe fehlt.',
      line: null,
    }));
}

function valueAt(values: ProfileValues, path: string): unknown {
  return path
    .split('.')
    .reduce<unknown>(
      (section, key) =>
        typeof section === 'object' && section !== null
          ? (section as Record<string, unknown>)[key]
          : undefined,
      values,
    );
}

/** Liest Abschnitte mit Zahlen, Wahrheitswerten und einfachem Text. Mehr TOML gibt es hier nicht. */
export function valuesOf(text: string): ProfileValues {
  const values: Record<string, unknown> = {};
  let section = values;
  for (const line of text.split('\n')) {
    const heading = /^\[(.+)]$/.exec(line.trim());
    const entry = /^(\w+) = (.+)$/.exec(line.trim());
    if (heading !== null) {
      section = (heading[1] ?? '').split('.').reduce<Record<string, unknown>>((outer, key) => {
        outer[key] ??= {};
        return outer[key] as Record<string, unknown>;
      }, values);
    } else if (entry !== null) {
      section[entry[1] ?? ''] = JSON.parse(entry[2] ?? 'null') as unknown;
    }
  }
  return values as ProfileValues;
}

/** Trägt Änderungen ein. Ein Abschnitt, den es noch nicht gibt, kommt ans Ende. */
export function withChanges(text: string, changes: readonly ProfileChange[]): string {
  return changes.reduce((content, { path, value }) => {
    const at = path.split('.');
    const key = at.at(-1) ?? '';
    if (typeof value === 'object' && value !== null) return `${content}\n[${path}]\n`;
    const heading = `[${at.slice(0, -1).join('.')}]`;
    const lines = content.split('\n').filter((line) => value !== null || line !== `[${path}]`);
    const start = lines.indexOf(heading);
    if (start < 0)
      return value === null ? lines.join('\n') : `${content}\n${heading}\n${entryOf(key, value)}\n`;
    const end = lines.findIndex((line, index) => index > start && line.startsWith('['));
    const stop = end < 0 ? lines.length : end;
    const found = lines.findIndex(
      (line, index) => index > start && index < stop && line.startsWith(`${key} = `),
    );
    const entry = value === null ? [] : [entryOf(key, value)];
    if (found >= 0) lines.splice(found, 1, ...entry);
    else lines.splice(start + 1, 0, ...entry);
    return lines.join('\n');
  }, text);
}

const entryOf = (key: string, value: ProfileValue) => `${key} = ${JSON.stringify(value)}`;
