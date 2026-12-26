import { vi, type Mock } from 'vitest';

import type { ProgramApi } from '../src/api/program-api';
import { parseServerDocument, type ApiEvent, type StatusMessage } from '../src/api/protocol';
import type { ProgramActionAvailability } from '../src/state/action-availability';
import { initialState, type MachineStoreState, type Message } from '../src/state/machine-store';
import { baseStatus, preview } from './status-fixtures';

export * from './status-fixtures';

/** Lies eine Statusnachricht so, wie es die Verbindung tut. */
export function parsed(document: unknown): StatusMessage {
  const message = parseServerDocument(document);
  if (message?.type !== 'status') throw new Error('Das ist kein Status.');
  return message;
}

export function storeState(changes: Partial<MachineStoreState> = {}): MachineStoreState {
  return { ...initialState, connection: 'online', status: baseStatus, lastSeq: 0, ...changes };
}

export function message(event: ApiEvent): Message {
  return { event, afterGap: false };
}

export const everythingAllowed: ProgramActionAvailability = {
  connected: true,
  load: true,
  start: true,
  pause: true,
  resume: true,
  stop: true,
  singleBlock: true,
  mdi: true,
};

/** Programmablage, die alles annimmt. Einzelne Antworten legt der Test fest. */
export function fakeProgramApi(): { [Name in keyof ProgramApi]: Mock<ProgramApi[Name]> } {
  const saved = { name: 'part.ngc', size_bytes: 10, modified_at: '2026-07-11T00:00:00Z' };
  return {
    list: vi.fn<ProgramApi['list']>().mockResolvedValue([saved]),
    upload: vi
      .fn<ProgramApi['upload']>()
      .mockImplementation((name) => Promise.resolve({ ...saved, name })),
    read: vi.fn<ProgramApi['read']>().mockResolvedValue('G21\nG999\nM2'),
    remove: vi.fn<ProgramApi['remove']>().mockResolvedValue(undefined),
    checkDraft: vi.fn<ProgramApi['checkDraft']>().mockResolvedValue(undefined),
    readLoaded: vi.fn<ProgramApi['readLoaded']>().mockResolvedValue('G21\nG0 X7\nM2'),
    loadedPreview: vi.fn<ProgramApi['loadedPreview']>().mockResolvedValue(preview),
  };
}
