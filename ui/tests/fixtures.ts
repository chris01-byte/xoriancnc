import { vi, type Mock } from 'vitest';

import type { ProgramApi, ProgramPreview } from '../src/api/program-api';
import type { ProgramCheck } from '../src/api/program-check';
import type { StatusData, StatusMessage, StatusPatch } from '../src/api/protocol';
import type { ProgramActionAvailability } from '../src/state/action-availability';

export const baseStatus: StatusData = {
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
  profile_activation: null,
  unavailable_functions: [],
  access: { role: 'operator', lan_enabled: false },
};

export function fullStatus(seq = 0, data: StatusData = baseStatus): StatusMessage {
  return { v: 1, type: 'status', seq, full: true, data: structuredClone(data) };
}

export function statusDelta(seq: number, data: StatusPatch): StatusMessage {
  return { v: 1, type: 'status', seq, full: false, data };
}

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
  program: Partial<StatusData['program']> = {},
  status: Partial<StatusData> = {},
): StatusData {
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
