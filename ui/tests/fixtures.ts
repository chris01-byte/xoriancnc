import { vi, type Mock } from 'vitest';

import type { ProgramApi, ProgramPreview } from '../src/api/program-api';
import type { ProgramCheck } from '../src/api/program-check';
import {
  parseServerDocument,
  type ApiEvent,
  type PendingToolChange,
  type StatusFields,
  type StatusMessage,
  type StatusPatch,
} from '../src/api/protocol';
import type { ProgramActionAvailability } from '../src/state/action-availability';
import { initialState, type MachineStoreState, type Message } from '../src/state/machine-store';

/** Die Uhr des Service hat einen anderen Nullpunkt als die der Seite. */
export function serviceTime(): number {
  return Math.round(performance.now()) + 7_000_000;
}

/** Ein Status, in dem alles lesbar ist. */
export const baseStatus: StatusFields = {
  activity: 'idle',
  machine_state: 'on',
  mode: 'manual',
  homed: { x: true, y: true, z: true },
  position: {
    machine: { x: 10, y: 20, z: -5 },
    work: { x: 1, y: 2, z: -0.5 },
    dtg: { x: 0, y: 0, z: 0 },
  },
  active_wcs: 'g54',
  tool: { number: 1, length_offset_active: false, length_offset_mm: 0 },
  overrides: { feed: 100, rapid: 100, spindle: 100 },
  spindle: {
    direction: 'stopped',
    rpm_set: 12000,
    rpm_actual: 11980,
    current_a: 2.4,
    temp_c: 36.5,
    drive_fault: { code: 0, text: 'Kein Umrichterfehler' },
    stale: false,
  },
  program: {
    state: 'none',
    name: null,
    line: null,
    total_lines: null,
    progress: null,
    path_index: null,
    single_block: false,
    remaining_seconds: null,
    remaining_paused: false,
    checksum: null,
    loaded_at: null,
    source: null,
  },
  preview_revision: 0,
  active_gcodes: ['G54'],
  active_mcodes: [],
  feed_rate_set: 500,
  io: {
    limits: {
      x: { min: false, max: false, home: false },
      y: { min: false, max: false, home: false },
      z: { min: false, max: false, home: false },
    },
    probe: false,
    probe_configured: true,
    toolsetter_configured: true,
    probe_parameters: {
      tip_diameter_mm: 4,
      fast_feed_mm_min: 120,
      fine_feed_mm_min: 30,
      max_search_distance_mm: 50,
      retract_distance_mm: 2,
    },
    estop_feedback: true,
    spindle_enable: false,
    warnings: [],
  },
  link: {
    service: 'connected',
    linuxcnc: 'connected',
    linuxcnc_failure: null,
    hostmot2: 'sim',
    modbus: 'sim',
  },
  release: { granted: true, heartbeat: true, card: null, drives: null, estop_chain: true },
  pending: [],
  tool_table_checksum: 'c'.repeat(64),
  profile_activation: null,
  unavailable_functions: [],
  access: { role: 'operator', lan_enabled: false },
};

/** Die erste Nachricht einer Verbindung, so wie der Service sie schickt. */
export function fullStatus(data: StatusFields = baseStatus, sentAt = serviceTime()) {
  return {
    v: 1,
    type: 'status',
    seq: 0,
    full: true,
    sent_at: sentAt,
    data: { ...structuredClone(data), invalid: [] },
  };
}

/** Jede weitere Nachricht. Unter `invalid` stehen die Felder, die sich nicht lesen lassen. */
export function statusDelta(
  seq: number,
  data: StatusPatch & { invalid?: string[] } = {},
  sentAt = serviceTime(),
) {
  return { v: 1, type: 'status', seq, full: false, sent_at: sentAt, data };
}

/** Lies eine Statusnachricht so, wie es die Verbindung tut. */
export function parsed(document: unknown): StatusMessage {
  const message = parseServerDocument(document);
  if (message?.type !== 'status') throw new Error('Das ist kein Status.');
  return message;
}

export function storeState(changes: Partial<MachineStoreState> = {}): MachineStoreState {
  return { ...initialState, connection: 'online', status: baseStatus, lastSeq: 0, ...changes };
}

export function apiEvent(number: number, changes: Partial<ApiEvent> = {}): ApiEvent {
  return {
    v: 1,
    type: 'event',
    event_id: `event-${number}`,
    number,
    name: 'message',
    severity: 'info',
    sender: 'service',
    message: `Meldung ${number}`,
    timestamp: '2026-12-24T10:00:00Z',
    ...changes,
  };
}

export function message(event: ApiEvent): Message {
  return { event, afterGap: false };
}

export const pendingToolChange: PendingToolChange = {
  event_id: 'change-1',
  kind: 'tool_change',
  tool: {
    tool: 2,
    pocket: 2,
    type: 'drill',
    length_mm: 20,
    diameter_mm: 4,
    comment: 'Bohrer 4 mm',
  },
  since: '2026-12-24T10:00:00Z',
  spindle_at_rest: true,
};

/** Das laufende Programm wartet auf T2. */
export const toolChangeStatus: StatusFields = {
  ...baseStatus,
  activity: 'tool_change',
  program: { ...baseStatus.program, state: 'active', name: 'part.ngc', total_lines: 10 },
  pending: [pendingToolChange],
};

export function acceptedResponse(id: string) {
  return { v: 1 as const, type: 'command.response' as const, id, status: 'accepted' as const };
}

export function rejectedResponse(id: string, reason: string, message?: string) {
  return {
    v: 1 as const,
    type: 'command.response' as const,
    id,
    status: 'rejected' as const,
    reason,
    message,
  };
}

/** Status mit geladenem Programm. */
export function withProgram(
  program: Partial<StatusFields['program']> = {},
  status: Partial<StatusFields> = {},
): StatusFields {
  return {
    ...baseStatus,
    ...status,
    program: {
      ...baseStatus.program,
      state: 'loaded',
      name: 'part.ngc',
      total_lines: 10,
      checksum: 'a'.repeat(64),
      loaded_at: '2026-07-11T10:02:00.000Z',
      source: 'unchanged',
      ...program,
    },
  };
}

export const programCheck: ProgramCheck = {
  check_id: 'check-1',
  program: 'part.ngc',
  findings: [],
  axes: {
    x: { min_mm: 5, max_mm: 120.5, travel_min_mm: 0, travel_max_mm: 400 },
    y: { min_mm: 5, max_mm: 60, travel_min_mm: 0, travel_max_mm: 300 },
    z: { min_mm: -30.25, max_mm: 0, travel_min_mm: -120, travel_max_mm: 0 },
  },
  tools: [
    { tool: 5, length_mm: 50 },
    { tool: 9, length_mm: null },
  ],
  origin: {
    wcs: 'g54',
    position: { x: 12.5, y: 20, z: -60 },
    rotation_deg: 0,
    g92_active: false,
    changed_at: null,
  },
  tool_changes: 0,
  estimated_seconds: 754,
};

export const preview: ProgramPreview = {
  v: 1,
  program: 'part.ngc',
  units: 'mm',
  generated_at: '2026-07-11T10:00:00Z',
  max_deviation_mm: 0.05,
  bounds: { min: [0, 0, 0], max: [1, 1, 1] },
  stats: { length_feed_mm: 1, length_rapid_mm: 0, path_count: 1 },
  tools: [],
  paths: [{ motion: 'feed', line: 1, tool: 1, points: [0, 0, 0, 1, 1, 1] }],
};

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
