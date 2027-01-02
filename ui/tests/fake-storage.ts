import { vi, type Mock } from 'vitest';

import type { RestorePlan, StorageApi, Stick } from '../src/api/storage-api';

export type FakeStorage = { [Name in keyof StorageApi]: Mock<StorageApi[Name]> };

/** Sicherung und Sticks ohne Service. Was niemand vorgibt, gibt es nicht. */
export function fakeStorage(changes: Partial<FakeStorage> = {}): FakeStorage {
  const nothing = () => Promise.reject(new Error('Danach hat niemand gefragt.'));
  return {
    backup: vi.fn<StorageApi['backup']>(nothing),
    check: vi.fn<StorageApi['check']>(nothing),
    restore: vi.fn<StorageApi['restore']>(nothing),
    sticks: vi.fn<StorageApi['sticks']>(() => Promise.resolve([])),
    readFromStick: vi.fn<StorageApi['readFromStick']>(nothing),
    writeToStick: vi.fn<StorageApi['writeToStick']>(nothing),
    ...changes,
  };
}

/** Diese Seite läuft im Fenster am Rechner der Maschine. */
export function atTheMachine(): void {
  vi.spyOn(navigator, 'userAgent', 'get').mockReturnValue(
    'Mozilla/5.0 (X11; Linux x86_64) Chrome/134.0.0.0 XorianScreen',
  );
}

export const stick: Stick = {
  id: 'sda1',
  label: 'WERKSTATT',
  free_bytes: 4_000_000_000,
  is_writable: true,
  files: [
    { path: 'teile/platte.NGC', size_bytes: 12_300, modified_at: '2026-12-30T10:00:00Z' },
    {
      path: 'Fraese-2026-12-31-120000.xoriancnc.tar.gz',
      size_bytes: 1_600_000,
      modified_at: '2026-12-31T12:00:00Z',
    },
  ],
  is_complete: true,
};

export const plan: RestorePlan = {
  plan_id: 'plan-1',
  created_at: '2026-12-31T12:00:00Z',
  release: '0.15.0-a1b2c3d4',
  machine: 'Fräse',
  is_this_machine: true,
  active_profile: { before: 'fraese', after: 'fraese' },
  changes: [
    { area: 'zero_points', new: [], changed: ['G54'], gone: ['G55'] },
    { area: 'programs', new: ['platte.ngc'], changed: [], gone: [] },
  ],
  proofs: 'kept',
  has_other_hal_lines: false,
};
